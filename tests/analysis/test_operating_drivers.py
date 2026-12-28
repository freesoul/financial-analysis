"""Milestone 7.2G-R9 tests: business-specific operating drivers and two-factor forecasts.

Deterministic and offline. The tests exercise extraction, validation, conflict handling,
segment coverage, sourced forward paths, surgical application to the revenue_growth
assumption, and metamorphic invariance (unit scaling / issuer naming / evidence order).
"""

from __future__ import annotations

import copy
import unittest

from invest.analysis.operating_drivers import (
    RECONCILIATION_TOLERANCE,
    apply_driver_forecast,
    build_business_driver_assessment,
    extract_operating_drivers,
    propose_driver_forecast,
)


def _ev(evidence_id: str, text: str, *, published: str = "2026-02-01", **extra) -> dict:
    record = {
        "evidence_id": evidence_id,
        "kind": "earnings_release_excerpt",
        "text": text,
        "published_at": published,
    }
    record.update(extra)
    return record


def _segments(*rows, consolidated=None, currency="USD") -> dict:
    return {
        "segments": list(rows),
        "consolidated_revenue": consolidated,
        "currency": currency,
    }


def _streaming_segment(revenue=525.0) -> dict:
    return _segments({"name": "Streaming", "revenue": revenue, "currency": "USD"}, consolidated=revenue)


def _subscriber_evidence() -> list[dict]:
    return [
        _ev("S1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025."),
        _ev("S2", "Average revenue per user was $12.50 for the year ended December 31, 2025 in the Streaming segment."),
    ]


def _subscriber_extract(evidence=None, segment_financials=None, *, as_of="2026-12-31") -> dict:
    return extract_operating_drivers(
        classification={},
        segment_financials=segment_financials or _streaming_segment(),
        evidence=_subscriber_evidence() if evidence is None else evidence,
        as_of=as_of,
    )


def _subscriber_forward(*, include_volume=True, include_price=True) -> dict:
    guidance = {}
    if include_volume:
        guidance["subscribers"] = {"status": "validated", "source": "FY2026 outlook", "values": [44.0e6, 46.0e6]}
    if include_price:
        guidance["arpu"] = {"status": "validated", "source": "FY2026 outlook", "values": [13.0, 13.5], "currency": "USD"}
    return guidance


def _forecast(drivers: dict, *, forward_guidance=None, horizon=2, revenue=525.0) -> dict:
    return propose_driver_forecast(
        drivers=drivers,
        history=[{"period_end": "2025-12-31", "metrics": {"revenue": revenue}}],
        horizon=horizon,
        forward_guidance=forward_guidance,
    )


class SubscriptionPairTests(unittest.TestCase):
    def test_subscribers_times_arpu_reconciles_to_segment_revenue(self):
        extracted = _subscriber_extract()
        pair = extracted["pairs"][0]

        self.assertTrue(extracted["available"])
        self.assertTrue(pair["reconciled"])
        self.assertEqual(pair["status"], "validated")
        self.assertEqual(pair["segment"], "Streaming")
        self.assertEqual(pair["volume_kind"], "subscribers")
        self.assertEqual(pair["price_kind"], "arpu")
        self.assertAlmostEqual(pair["computed_revenue"], 42.0e6 * 12.5)
        self.assertAlmostEqual(pair["reported_revenue_absolute"], 525.0e6)
        self.assertEqual(pair["revenue_scale"], 1e6)
        self.assertLessEqual(pair["difference_pct"], RECONCILIATION_TOLERANCE)
        self.assertEqual(pair["currency"], "USD")

        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}
        self.assertEqual(by_kind["subscribers"]["value"], 42.0e6)
        self.assertEqual(by_kind["subscribers"]["basis"], "point_in_time")
        self.assertEqual(by_kind["arpu"]["value"], 12.5)
        self.assertEqual(by_kind["arpu"]["currency"], "USD")
        self.assertEqual(by_kind["arpu"]["period_end"], "2025-12-31")

    def test_sourced_forward_subscribers_and_arpu_produce_revenue_growth(self):
        extracted = _subscriber_extract()
        forecast = _forecast(extracted, forward_guidance=_subscriber_forward())

        self.assertTrue(forecast["available"])
        expected = [
            round(44.0e6 * 13.0 / 525.0e6 - 1.0, 10),
            round(46.0e6 * 13.5 / (44.0e6 * 13.0) - 1.0, 10),
        ]
        self.assertEqual(forecast["revenue_growth"], expected)
        self.assertEqual([row["year"] for row in forecast["basis"]], [2026, 2027])
        self.assertEqual(forecast["basis"][0]["volume"], 44.0e6)
        self.assertEqual(forecast["basis"][0]["price"], 13.0)
        self.assertIn("FY2026 outlook", forecast["basis"][0]["source"])
        self.assertEqual(forecast["pair_id"], extracted["pairs"][0]["pair_id"])

    def test_missing_forward_subscriber_path_refuses_without_inventing_numbers(self):
        extracted = _subscriber_extract()
        forecast = _forecast(extracted, forward_guidance=_subscriber_forward(include_volume=False))

        self.assertFalse(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [])
        self.assertEqual(forecast["basis"], [])
        refusal = forecast["refusals"][0]
        self.assertEqual(refusal["reason"], "missing_forward_path")
        self.assertEqual(refusal["factor"], "volume")
        self.assertEqual(refusal["kind"], "subscribers")
        self.assertIn("subscribers", refusal["detail"])
        self.assertIsNone(forecast["base_revenue"])

    def test_reconciliation_tolerance_is_five_percent(self):
        with self.subTest("within tolerance"):
            extracted = _subscriber_extract(segment_financials=_streaming_segment(550.0))
            self.assertTrue(extracted["pairs"][0]["reconciled"])
            self.assertLessEqual(extracted["pairs"][0]["difference_pct"], RECONCILIATION_TOLERANCE)
        with self.subTest("outside tolerance"):
            extracted = _subscriber_extract(segment_financials=_streaming_segment(560.0))
            pair = extracted["pairs"][0]
            self.assertFalse(pair["reconciled"])
            self.assertEqual(pair["reason"], "reconciliation_failed")
            self.assertIn("reconciliation_failed", [item["reason"] for item in extracted["refusals"]])


class DriverValidationTests(unittest.TestCase):
    def test_occupancy_take_rate_and_backlog_are_validated(self):
        segment_financials = _segments({"name": "Hotels", "revenue": 100.0, "currency": "USD"}, consolidated=100.0)
        evidence = [
            _ev("O1", "Occupancy was 85% for the year ended December 31, 2025 in the Hotels segment."),
            _ev("O2", "Take rate was 15% for the year ended December 31, 2025 in the Hotels segment."),
            _ev("O3", "Backlog was $1.5 billion as of December 31, 2025 in the Hotels segment."),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}

        self.assertEqual(by_kind["occupancy"]["status"], "validated")
        self.assertAlmostEqual(by_kind["occupancy"]["value"], 0.85)
        self.assertEqual(by_kind["occupancy"]["unit"], "fraction")
        self.assertEqual(by_kind["take_rate"]["status"], "validated")
        self.assertAlmostEqual(by_kind["take_rate"]["value"], 0.15)
        self.assertEqual(by_kind["backlog"]["status"], "validated")
        self.assertAlmostEqual(by_kind["backlog"]["value"], 1.5e9)
        self.assertEqual(by_kind["backlog"]["currency"], "USD")
        self.assertEqual(by_kind["backlog"]["basis"], "point_in_time")

    def test_out_of_range_fraction_is_refused_with_no_value(self):
        segment_financials = _segments({"name": "Hotels", "revenue": 100.0, "currency": "USD"}, consolidated=100.0)
        evidence = [_ev("O1", "Occupancy was 120% for the year ended December 31, 2025 in the Hotels segment.")]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        driver = extracted["drivers"][0]

        self.assertEqual(driver["status"], "refused")
        self.assertIsNone(driver["value"])
        self.assertTrue(any(item["reason"] == "fraction_out_of_range" for item in extracted["refusals"]))

    def test_contradictory_values_are_refused_and_no_value_is_selected(self):
        evidence = [
            _ev("C1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025."),
            _ev("C2", "The Streaming segment reported ending paid subscribers of 43.0 million as of December 31, 2025."),
            _ev("C3", "Average revenue per user was $12.50 for the year ended December 31, 2025 in the Streaming segment."),
        ]
        extracted = _subscriber_extract(evidence)
        subscriber_rows = [driver for driver in extracted["drivers"] if driver["kind"] == "subscribers"]

        self.assertEqual(len(subscriber_rows), 1)
        self.assertEqual(subscriber_rows[0]["status"], "refused")
        self.assertIsNone(subscriber_rows[0]["value"])
        self.assertEqual(sorted(subscriber_rows[0]["evidence_ids"]), ["C1", "C2"])
        conflict = next(item for item in extracted["refusals"] if item["reason"] == "contradictory_values")
        self.assertIn("42", conflict["detail"])
        self.assertIn("43", conflict["detail"])
        self.assertFalse(any(pair["reconciled"] for pair in extracted["pairs"]))

    def test_stock_count_requires_average_or_ending_basis(self):
        evidence = [_ev("M1", "The company reported 42.0 million subscribers.", metadata={"period_end": "2025-12-31"})]
        extracted = _subscriber_extract(evidence)
        driver = extracted["drivers"][0]

        self.assertEqual(driver["status"], "qualitative")
        self.assertEqual(driver["basis"], "unstated")
        self.assertEqual(driver["value"], 42.0e6)
        self.assertTrue(any("basis" in limitation for limitation in driver["limitations"]))
        # A missing period likewise downgrades to qualitative (never quantitative).
        no_period = extract_operating_drivers(
            classification={},
            segment_financials=_streaming_segment(),
            evidence=[_ev("P1", "Average revenue per user was $12.50 in the Streaming segment.")],
            as_of="2026-12-31",
        )
        driver = no_period["drivers"][0]
        self.assertEqual(driver["status"], "qualitative")
        self.assertEqual(driver["period_end"], "2026-12-31")
        self.assertEqual(driver["value"], 12.5)
        self.assertTrue(any("period" in limitation for limitation in driver["limitations"]))
        self.assertFalse(any(pair["reconciled"] for pair in no_period["pairs"]))
        # And a future-dated driver is qualitative too.
        future = _subscriber_extract([_ev("F1", "The Streaming segment reported ending paid subscribers of 10.0 million as of December 31, 2027.")], as_of="2026-12-31")
        driver = future["drivers"][0]
        self.assertEqual(driver["status"], "qualitative")
        self.assertEqual(driver["period_end"], "2027-12-31")
        self.assertTrue(any("after as_of" in limitation for limitation in driver["limitations"]))

    def test_factor_period_mismatch_is_refused_explicitly(self):
        evidence = [
            _ev("S1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025."),
            _ev("S2", "Average revenue per user was $12.50 for the year ended December 31, 2024 in the Streaming segment."),
        ]
        extracted = _subscriber_extract(evidence)

        self.assertFalse(any(pair["reconciled"] for pair in extracted["pairs"]))
        refusal = next(item for item in extracted["refusals"] if item["reason"] == "factor_period_mismatch")
        self.assertEqual(refusal["stage"], "reconciliation")
        self.assertIn("2024-12-31", refusal["detail"])
        self.assertIn("2025-12-31", refusal["detail"])

    def test_missing_currency_is_refused_and_never_becomes_zero(self):
        segment_financials = _streaming_segment()
        evidence = [
            _ev("S1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025."),
            _ev("S2", "Average revenue per user was 12.50 for the year ended December 31, 2025 in the Streaming segment."),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        arpu = next(driver for driver in extracted["drivers"] if driver["kind"] == "arpu")

        self.assertEqual(arpu["status"], "refused")
        self.assertIsNone(arpu["value"])
        self.assertTrue(any(item["reason"] == "currency_required" for item in extracted["refusals"]))
        self.assertFalse(any(pair["reconciled"] for pair in extracted["pairs"]))
        # A mismatched (EUR) price currency refuses the pair explicitly.
        mismatched = extract_operating_drivers(
            classification={},
            segment_financials=_streaming_segment(),
            evidence=[
                _ev("S1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025."),
                _ev("S2", "Average revenue per user was EUR 12.50 for the year ended December 31, 2025 in the Streaming segment."),
            ],
            as_of="2026-12-31",
        )
        pair = mismatched["pairs"][0]
        self.assertFalse(pair["reconciled"])
        self.assertEqual(pair["status"], "refused")
        self.assertEqual(pair["reason"], "currency_mismatch")

    def test_evidence_after_as_of_is_ignored(self):
        segment_financials = _streaming_segment()
        evidence = [
            _ev("S1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025.", published="2026-02-01"),
            _ev("S2", "Average revenue per user was $12.50 for the year ended December 31, 2025 in the Streaming segment.", published="2027-01-01"),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")

        self.assertEqual(extracted["provenance"]["evidence_count"], 1)
        self.assertFalse(any(driver["kind"] == "arpu" for driver in extracted["drivers"]))


class MultiSegmentTests(unittest.TestCase):
    def _partial_segments(self) -> dict:
        return _segments(
            {"name": "Streaming", "revenue": 525.0, "currency": "USD"},
            {"name": "Ads", "revenue": 100.0, "currency": "USD"},
            consolidated=625.0,
        )

    def test_partial_segment_coverage_refuses_quantitative_path(self):
        extracted = _subscriber_extract(segment_financials=self._partial_segments())
        coverage = extracted["coverage"]

        self.assertTrue(coverage["multi_segment"])
        self.assertFalse(coverage["complete"])
        self.assertAlmostEqual(coverage["coverage_fraction"], 0.84)
        forecast = _forecast(extracted, forward_guidance=_subscriber_forward(), revenue=625.0)
        self.assertFalse(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [])
        refusal = forecast["refusals"][0]
        self.assertEqual(refusal["reason"], "incomplete_segment_coverage")
        self.assertIn("84.0%", refusal["detail"])

    def test_complete_segment_coverage_aggregates_two_factor_paths(self):
        segment_financials = _segments(
            {"name": "Streaming", "revenue": 525.0, "currency": "USD"},
            {"name": "Ads", "revenue": 250.0, "currency": "USD"},
            consolidated=775.0,
        )
        evidence = [
            *_subscriber_evidence(),
            _ev(
                "A1",
                "The Ads segment shipped 2.0 million units and realized an average selling price of $125.00 per unit for the year ended December 31, 2025.",
            ),
        ]
        extracted = _subscriber_extract(evidence, segment_financials)
        self.assertTrue(extracted["coverage"]["complete"])
        self.assertAlmostEqual(extracted["coverage"]["coverage_fraction"], 1.0)

        forecast = _forecast(
            extracted,
            forward_guidance={
                "subscribers": {"segments": {"Streaming": {"status": "validated", "source": "streaming outlook", "values": [44.0e6]}}},
                "arpu": {"segments": {"Streaming": {"status": "validated", "source": "streaming arpu", "values": [13.0], "currency": "USD"}}},
                "units": {"segments": {"Ads": {"status": "validated", "source": "ads capacity", "values": [2.2e6]}}},
                "price": {"segments": {"Ads": {"status": "validated", "source": "ads price", "values": [130.0], "currency": "USD"}}},
            },
            horizon=1,
            revenue=775.0,
        )
        self.assertTrue(forecast["available"])
        expected_revenue = 44.0e6 * 13.0 + 2.2e6 * 130.0
        self.assertEqual(forecast["revenue_growth"], [round(expected_revenue / 775.0e6 - 1.0, 10)])
        self.assertIsNone(forecast["pair_id"])
        self.assertEqual(len(forecast["pair_ids"]), 2)
        self.assertIsNone(forecast["basis"][0]["volume"])
        self.assertEqual({row["segment"] for row in forecast["basis"][0]["segments"]}, {"Streaming", "Ads"})


class ApplyDriverForecastTests(unittest.TestCase):
    def _assumptions(self) -> list[dict]:
        return [
            {
                "assumption_id": "fallback_revenue_growth",
                "metric": "revenue_growth",
                "values": [0.05, 0.05],
                "unit": "fraction",
                "provenance": "independent_forecast",
                "evidence_ids": ["OLD"],
                "rationale": "prior independent assumption",
            },
            {
                "metric": "ebit_margin",
                "values": [0.20, 0.20],
                "unit": "fraction",
                "provenance": "independent_forecast",
                "evidence_ids": [],
                "rationale": "margin independent assumption",
            },
        ]

    def _forecast(self) -> dict:
        return _forecast(_subscriber_extract(), forward_guidance=_subscriber_forward())

    def test_apply_replaces_revenue_growth_once_and_preserves_prior(self):
        assumptions = self._assumptions()
        original = copy.deepcopy(assumptions)
        forecast = self._forecast()
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=forecast)

        self.assertTrue(meta["applied"])
        self.assertTrue(meta["replaced"])
        self.assertFalse(meta["refused"])
        self.assertEqual(meta["prior_values"], [0.05, 0.05])
        self.assertEqual(meta["prior_provenance"], "independent_forecast")
        self.assertEqual(rows[0]["values"], forecast["revenue_growth"])
        self.assertEqual(rows[0]["provenance"], "derived_calculation")
        self.assertEqual(rows[0]["driver_forecast"]["prior_values"], [0.05, 0.05])
        self.assertEqual(rows[0]["driver_forecast"]["prior_provenance"], "independent_forecast")
        self.assertEqual(len([row for row in rows if row.get("metric") == "revenue_growth"]), 1)
        self.assertEqual(rows[1], original[1])
        self.assertEqual(assumptions, original)

        rows_again, meta_again = apply_driver_forecast(assumptions=rows, driver_forecast=forecast)
        self.assertFalse(meta_again["applied"])
        self.assertTrue(meta_again["already_applied"])
        self.assertTrue(meta_again["refused"])
        self.assertEqual(rows_again[0]["values"], forecast["revenue_growth"])
        self.assertEqual(len([row for row in rows_again if row.get("metric") == "revenue_growth"]), 1)

    def test_unavailable_forecast_leaves_assumptions_unchanged(self):
        assumptions = self._assumptions()
        original = copy.deepcopy(assumptions)
        refusal = {"available": False, "revenue_growth": [], "refusals": [{"reason": "missing_forward_path"}], "limitations": []}
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=refusal)

        self.assertFalse(meta["applied"])
        self.assertTrue(meta["refused"])
        self.assertIn("missing_forward_path", meta["reasons"])
        self.assertEqual(rows, original)
        self.assertEqual(assumptions, original)
        # Horizon mismatch is likewise refused without editing the assumptions.
        assumptions = self._assumptions()
        original = copy.deepcopy(assumptions)
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast={"available": True, "revenue_growth": [0.1, 0.1, 0.1], "pair_id": "p", "pair_ids": ["p"], "evidence_ids": ["E"]})
        self.assertFalse(meta["applied"])
        self.assertTrue(meta["refused"])
        self.assertTrue(any("horizon_mismatch" in reason for reason in meta["reasons"]))
        self.assertEqual(rows, original)
        # And a missing revenue row is refused, never added.
        assumptions = [row for row in self._assumptions() if row["metric"] != "revenue_growth"]
        original = copy.deepcopy(assumptions)
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=self._forecast())
        self.assertFalse(meta["applied"])
        self.assertTrue(meta["refused"])
        self.assertIn("revenue_growth_assumption_row_missing", meta["reasons"])
        self.assertEqual(rows, original)


class DeterminismAndMetamorphicTests(unittest.TestCase):
    def test_equivalent_scale_units_and_issuer_rename_do_not_change_economics(self):
        def run(scale_text: str, issuer: str) -> tuple[dict, dict]:
            segment_financials = _segments({"name": "Streaming", "revenue": 15000.0, "currency": "USD"}, consolidated=15000.0)
            evidence = [
                _ev("B1", f"{issuer} reported ending paid subscribers of {scale_text} as of December 31, 2025 in the Streaming segment."),
                _ev("B2", "Average revenue per user was $12.50 for the year ended December 31, 2025 in the Streaming segment."),
            ]
            extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
            forecast = _forecast(
                extracted,
                forward_guidance={
                    "subscribers": {"status": "validated", "source": "subscriber outlook", "values": [1.3e9, 1.4e9]},
                    "arpu": {"status": "validated", "source": "arpu outlook", "values": [13.0, 14.0], "currency": "USD"},
                },
                revenue=15000.0,
            )
            return extracted, forecast

        extracted_a, forecast_a = run("1.2 billion", "Acme Streaming Inc.")
        extracted_b, forecast_b = run("1200 million", "Globex Media Ltd.")

        self.assertEqual(extracted_a["drivers"], extracted_b["drivers"])
        subscribers = next(driver for driver in extracted_a["drivers"] if driver["kind"] == "subscribers")
        self.assertEqual(subscribers["value"], 1.2e9)
        self.assertEqual(forecast_a["revenue_growth"], forecast_b["revenue_growth"])
        self.assertEqual(forecast_a["basis"][0]["volume"], forecast_b["basis"][0]["volume"])
        self.assertEqual(forecast_a["basis"][0]["price"], forecast_b["basis"][0]["price"])

    def test_equivalent_units_in_same_extraction_merge_without_conflict(self):
        segment_financials = _segments({"name": "Streaming", "revenue": 15000.0, "currency": "USD"}, consolidated=15000.0)
        evidence = [
            _ev("B1", "Acme reported ending paid subscribers of 1.2 billion as of December 31, 2025 in the Streaming segment."),
            _ev("B2", "Acme reported ending paid subscribers of 1200 million as of December 31, 2025 in the Streaming segment."),
            _ev("B3", "Average revenue per user was $12.50 for the year ended December 31, 2025 in the Streaming segment."),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        subscribers = [driver for driver in extracted["drivers"] if driver["kind"] == "subscribers"]

        self.assertEqual(len(subscribers), 1)
        self.assertEqual(subscribers[0]["value"], 1.2e9)
        self.assertEqual(subscribers[0]["status"], "validated")
        self.assertEqual(sorted(subscribers[0]["evidence_ids"]), ["B1", "B2"])
        self.assertFalse(any(item["reason"] == "contradictory_values" for item in extracted["refusals"]))
        self.assertTrue(extracted["pairs"][0]["reconciled"])

    def test_evidence_order_does_not_change_extraction_or_forecast(self):
        evidence = _subscriber_evidence()
        forward = _subscriber_forward()
        extracted_a = _subscriber_extract(evidence)
        extracted_b = _subscriber_extract(list(reversed(evidence)))
        self.assertEqual(extracted_a["drivers"], extracted_b["drivers"])
        self.assertEqual(extracted_a["pairs"], extracted_b["pairs"])
        self.assertEqual(extracted_a["coverage"], extracted_b["coverage"])
        self.assertEqual(_forecast(extracted_a, forward_guidance=forward), _forecast(extracted_b, forward_guidance=forward))

    def test_missing_data_never_becomes_zero(self):
        extracted = extract_operating_drivers(
            classification={},
            segment_financials=_streaming_segment(),
            evidence=[],
            as_of="2026-12-31",
        )
        self.assertFalse(extracted["available"])
        self.assertEqual(extracted["drivers"], [])
        self.assertEqual(extracted["pairs"], [])
        self.assertFalse(extracted["coverage"]["complete"])

        forecast = _forecast(extracted, forward_guidance=_subscriber_forward())
        self.assertFalse(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [])
        self.assertEqual(forecast["basis"], [])
        self.assertEqual(forecast["refusals"][0]["reason"], "no_reconciled_two_factor_pair")
        self.assertNotIn(0.0, forecast["revenue_growth"])


def _non_pair_evidence() -> list[dict]:
    return [
        _ev(
            "N1",
            "Q4 2026 revenue of $13.4 billion, up 12% year over year. "
            "Revenue grew 12% year over year (+11% on an F/X neutral basis). "
            "Operating margin of 24% and operating margin expanded 200 basis points year over year.",
            published="2026-10-20",
        )
    ]


def _non_pair_extract(evidence=None, *, as_of="2027-03-31") -> dict:
    return extract_operating_drivers(
        classification={},
        segment_financials={},
        evidence=_non_pair_evidence() if evidence is None else evidence,
        as_of=as_of,
    )


class NonPairOperatingDriverTests(unittest.TestCase):
    def test_netflix_like_excerpt_yields_revenue_growth_fx_and_margin_drivers(self):
        extracted = _non_pair_extract()
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}

        self.assertTrue(extracted["available"])
        self.assertGreaterEqual(extracted["driver_count"], 3)
        for kind in ("revenue", "revenue_growth", "fx_neutral_growth", "fx", "operating_margin"):
            self.assertIn(kind, extracted["discovered_kinds"])
            self.assertIn(by_kind[kind]["status"], {"validated", "partial"})
        self.assertAlmostEqual(by_kind["revenue"]["value"], 13.4e9)
        self.assertEqual(by_kind["revenue"]["currency"], "USD")
        self.assertEqual(by_kind["revenue"]["period_end"], "2026-12-31")
        self.assertAlmostEqual(by_kind["revenue_growth"]["value"], 0.12)
        self.assertAlmostEqual(by_kind["fx_neutral_growth"]["value"], 0.11)
        self.assertAlmostEqual(by_kind["fx"]["value"], 0.01)
        self.assertIn("reported revenue growth", by_kind["fx"]["limitations"][0])
        self.assertAlmostEqual(by_kind["operating_margin"]["value"], 0.24)
        self.assertAlmostEqual(by_kind["margin_change"]["value"], 0.02)

        self.assertEqual(extracted["pairs"], [])
        for pair_kind in ("subscribers", "units", "volume", "price", "arpu"):
            self.assertNotIn(pair_kind, by_kind)

    def test_volume_and_price_growth_capture_pair_when_revenue_reconciles(self):
        segment_financials = _segments({"name": "Devices", "revenue": 250.0, "currency": "USD"}, consolidated=250.0)
        evidence = [
            _ev(
                "V1",
                "For the year ended December 31, 2025, unit volume grew 3%, price/mix +2%, while the Devices segment shipped 10.0 million units at an average selling price of $25.00 per unit.",
            )
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}

        self.assertAlmostEqual(by_kind["volume_growth"]["value"], 0.03)
        self.assertAlmostEqual(by_kind["price_growth"]["value"], 0.02)
        self.assertAlmostEqual(by_kind["units"]["value"], 10.0e6)
        self.assertAlmostEqual(by_kind["price"]["value"], 25.0)
        pair = extracted["pairs"][0]
        self.assertTrue(pair["reconciled"])
        self.assertEqual(pair["volume_kind"], "units")
        self.assertEqual(pair["price_kind"], "price")
        self.assertAlmostEqual(pair["computed_revenue"], 250.0e6)

    def test_software_arr_rpo_and_revenue_growth_are_captured(self):
        evidence = [
            _ev(
                "W1",
                "For the year ended December 31, 2025, ARR was $1.2 billion, RPO of $3.4 billion, and subscription revenue grew 18% year over year.",
            )
        ]
        extracted = _non_pair_extract(evidence, as_of="2026-12-31")
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}

        self.assertIn("arr", extracted["discovered_kinds"])
        self.assertIn("rpo", extracted["discovered_kinds"])
        self.assertIn("revenue_growth", extracted["discovered_kinds"])
        self.assertEqual(by_kind["arr"]["status"], "validated")
        self.assertAlmostEqual(by_kind["arr"]["value"], 1.2e9)
        self.assertEqual(by_kind["arr"]["currency"], "USD")
        self.assertEqual(by_kind["rpo"]["status"], "validated")
        self.assertAlmostEqual(by_kind["rpo"]["value"], 3.4e9)
        self.assertEqual(by_kind["rpo"]["currency"], "USD")
        self.assertAlmostEqual(by_kind["revenue_growth"]["value"], 0.18)
        self.assertEqual(by_kind["revenue_growth"]["period_end"], "2025-12-31")

    def test_no_numeric_kpi_yields_zero_drivers_and_explains_search(self):
        evidence = [_ev("Z1", "Management discussed subscriber engagement, brand strength and content strategy without disclosing any figures.")]
        extracted = _non_pair_extract(evidence, as_of="2026-12-31")

        self.assertFalse(extracted["available"])
        self.assertEqual(extracted["driver_count"], 0)
        self.assertEqual(extracted["discovered_kinds"], [])
        self.assertTrue(extracted["refusals"])
        refusal = next(item for item in extracted["refusals"] if item["reason"] == "no_numeric_operating_driver")
        self.assertIn("searched", refusal["detail"])
        self.assertIn("revenue", refusal["detail"])
        self.assertIn("subscribers", refusal["detail"])
        self.assertTrue(extracted["limitations"])


class GrowthBasedForecastTests(unittest.TestCase):
    def _extracted(self) -> dict:
        return _non_pair_extract()

    def _history(self) -> list[dict]:
        return [{"period_end": "2026-12-31", "metrics": {"revenue": 13.4e9}}]

    def _propose(self, forward_guidance) -> dict:
        return propose_driver_forecast(
            drivers=self._extracted(),
            history=self._history(),
            horizon=2,
            forward_guidance=forward_guidance,
        )

    def _assumptions(self) -> list[dict]:
        return [
            {"metric": "revenue_growth", "values": [0.05, 0.05], "unit": "fraction", "provenance": "independent_forecast", "evidence_ids": ["OLD"], "rationale": "prior"},
            {"metric": "ebit_margin", "values": [0.20, 0.20], "unit": "fraction", "provenance": "independent_forecast", "evidence_ids": [], "rationale": "prior margin"},
        ]

    def test_validated_forward_growth_produces_and_applies_once(self):
        forecast = self._propose({"revenue_growth": {"status": "validated", "source": "Q4 2026 shareholder letter outlook", "values": [0.12, 0.09], "evidence_ids": ["G1"]}})

        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["basis_kind"], "growth")
        self.assertEqual(forecast["revenue_growth"], [0.12, 0.09])
        self.assertEqual(forecast["pair_ids"], [])
        self.assertIsNone(forecast["pair_id"])
        self.assertEqual(forecast["base_revenue"], 13.4e9)
        self.assertEqual(forecast["base_year"], 2026)
        self.assertEqual([row["year"] for row in forecast["basis"]], [2027, 2028])
        self.assertIn("shareholder letter", forecast["basis"][0]["source"])
        self.assertEqual(forecast["evidence_ids"], ["G1"])

        assumptions = self._assumptions()
        original = copy.deepcopy(assumptions)
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=forecast)

        self.assertTrue(meta["applied"])
        self.assertTrue(meta["replaced"])
        self.assertFalse(meta["refused"])
        self.assertEqual(meta["basis_kind"], "growth")
        self.assertEqual(meta["prior_values"], [0.05, 0.05])
        self.assertEqual(meta["prior_provenance"], "independent_forecast")
        self.assertEqual(rows[0]["values"], [0.12, 0.09])
        self.assertEqual(rows[0]["driver_forecast"]["prior_values"], [0.05, 0.05])
        self.assertIn("growth-based", rows[0]["mechanism"])
        self.assertEqual(assumptions, original)

        rows_again, meta_again = apply_driver_forecast(assumptions=rows, driver_forecast=forecast)
        self.assertFalse(meta_again["applied"])
        self.assertTrue(meta_again["already_applied"])
        self.assertTrue(meta_again["refused"])
        self.assertEqual(rows_again[0]["values"], [0.12, 0.09])
        self.assertEqual(len([row for row in rows_again if row.get("metric") == "revenue_growth"]), 1)

    def test_unvalidated_or_missing_forward_growth_is_refused(self):
        cases = {
            "unvalidated": {"revenue_growth": {"status": "draft", "source": "rumor", "values": [0.12, 0.09]}},
            "no_source": {"revenue_growth": {"status": "validated", "source": "", "values": [0.12, 0.09]}},
            "missing": None,
        }
        for label, guidance in cases.items():
            with self.subTest(label=label):
                forecast = self._propose(guidance)
                self.assertFalse(forecast["available"])
                self.assertEqual(forecast["revenue_growth"], [])
                self.assertEqual(forecast["basis"], [])
                self.assertTrue(forecast["refusals"])

                assumptions = self._assumptions()
                original = copy.deepcopy(assumptions)
                rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=forecast)
                self.assertFalse(meta["applied"])
                self.assertTrue(meta["refused"])
                self.assertEqual(rows, original)
                self.assertEqual(assumptions, original)

        unvalidated = self._propose(cases["unvalidated"])
        self.assertIn("forward_path_not_validated", [item["reason"] for item in unvalidated["refusals"]])
        missing = self._propose(cases["missing"])
        self.assertIn("missing_forward_growth_basis", [item["reason"] for item in missing["refusals"]])

    def test_fx_neutral_forward_growth_combines_with_a_validated_fx_effect(self):
        forecast = self._propose(
            {
                "fx_neutral_growth": {"status": "validated", "source": "company outlook", "values": [0.10, 0.08]},
                "fx": {"status": "validated", "source": "FX plan", "values": [0.01, 0.01]},
            }
        )

        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["basis_kind"], "growth")
        self.assertEqual(forecast["revenue_growth"], [round(1.10 * 1.01 - 1.0, 10), round(1.08 * 1.01 - 1.0, 10)])
        self.assertEqual(forecast["basis"][0]["growth_kind"], "fx_neutral_growth+fx")
        self.assertIn("FX plan", forecast["basis"][0]["source"])


class MonetaryNormalizationTests(unittest.TestCase):
    def test_revenue_scale_context_is_recorded_and_normalized_to_millions(self):
        evidence = [
            _ev(
                "F1",
                "NFLX revenue = 49,734.633 USD million (or million shares) from SEC companyfacts annual period 2025-12-31; basis reported/derived.",
                kind="sec_company_fact",
                metadata={"metric": "revenue", "period_end": "2025-12-31"},
            ),
            _ev("Q1", "In Q4 2026, we expect revenue of $13.4 billion, which represents year over year growth of 12%.", published="2026-10-20"),
            _ev("Y1", "Our guidance for the full year 2026 expects revenue of $51.1B, or growth of 13%.", published="2026-10-20"),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials={}, evidence=evidence, as_of="2027-03-31")
        revenues = [driver for driver in extracted["drivers"] if driver["kind"] == "revenue" and driver["status"] != "refused"]
        by_period = {(driver["period_end"], driver["period_type"]): driver for driver in revenues}

        annual_2025 = by_period[("2025-12-31", "annual")]
        self.assertEqual(annual_2025["category"], "financial_observation")
        self.assertEqual(annual_2025["value_scale"], 1e6)
        self.assertEqual(annual_2025["value_scale_source"], "explicit_word")
        self.assertEqual(annual_2025["value_scale_text"], "million")
        self.assertAlmostEqual(annual_2025["normalized_value"], 49734.633)
        self.assertEqual(annual_2025["normalized_unit"], "millions")
        self.assertEqual(annual_2025["currency"], "USD")
        self.assertEqual(annual_2025["status"], "validated")

        quarterly_2026 = by_period[("2026-12-31", "quarterly")]
        self.assertEqual(quarterly_2026["value_scale"], 1e9)
        self.assertEqual(quarterly_2026["value_scale_source"], "explicit_word")
        self.assertEqual(quarterly_2026["value_scale_text"], "billion")
        self.assertAlmostEqual(quarterly_2026["normalized_value"], 13400.0)

        annual_2026 = by_period[("2026-12-31", "annual")]
        self.assertEqual(annual_2026["value_scale"], 1e9)
        self.assertEqual(annual_2026["value_scale_source"], "explicit_word")
        self.assertEqual(annual_2026["value_scale_text"], "b")
        self.assertAlmostEqual(annual_2026["normalized_value"], 51100.0)

        self.assertEqual(extracted["counts"]["financial_observations"], 3)
        self.assertEqual(extracted["driver_count"], extracted["counts"]["drivers"])
        self.assertEqual(extracted["counts"]["operating_kpis"], extracted["counts"]["drivers"])

    def test_revenue_without_scale_word_is_partial_and_never_validated_absolute(self):
        evidence = [_ev("R1", "Revenue of $49,734.633 for the year ended December 31, 2025.")]
        extracted = extract_operating_drivers(classification={}, segment_financials={}, evidence=evidence, as_of="2026-12-31")
        revenue = next(driver for driver in extracted["drivers"] if driver["kind"] == "revenue")

        self.assertEqual(revenue["status"], "partial")
        self.assertEqual(revenue["value"], 49734.633)
        self.assertEqual(revenue["value_scale"], 1.0)
        self.assertEqual(revenue["value_scale_source"], "assumed")
        self.assertIsNone(revenue["value_scale_text"])
        self.assertAlmostEqual(revenue["normalized_value"], 0.049734633)
        self.assertEqual(revenue["normalized_unit"], "millions")
        self.assertIn("scale not explicit; normalized to millions assuming unscaled input", revenue["limitations"])
        self.assertEqual(extracted["counts"]["financial_observations"], 1)
        self.assertEqual(extracted["counts"]["operating_kpis"], 0)
        self.assertEqual(extracted["driver_count"], 0)
        self.assertFalse(extracted["available"])

    def test_subscriber_arpu_pair_and_growth_are_operating_kpis(self):
        evidence = [
            *_subscriber_evidence(),
            _ev("G1", "Revenue grew 12% year over year for the year ended December 31, 2025 in the Streaming segment."),
        ]
        extracted = _subscriber_extract(evidence)
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}
        counts = extracted["counts"]

        for kind in ("subscribers", "arpu", "revenue_growth"):
            self.assertEqual(by_kind[kind]["category"], "operating_kpi")
        self.assertGreaterEqual(counts["operating_kpis"], 3)
        self.assertGreaterEqual(counts["economic_drivers"], 3)
        self.assertEqual(counts["financial_observations"], 0)
        self.assertEqual(counts["drivers"], counts["operating_kpis"])
        self.assertEqual(extracted["driver_count"], counts["drivers"])
        self.assertEqual(counts["reconciled_identities"], 1)
        self.assertTrue(extracted["available"])

    def test_quarterly_and_annual_revenue_are_retained_distinctly(self):
        evidence = [
            _ev("Q1", "Q4 2026 revenue of $13.4 billion."),
            _ev("Y1", "Full year 2026 revenue of $51.1 billion."),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials={}, evidence=evidence, as_of="2027-03-31")
        revenues = [driver for driver in extracted["drivers"] if driver["kind"] == "revenue" and driver["status"] != "refused"]

        self.assertEqual(len(revenues), 2)
        self.assertEqual({driver["period_type"] for driver in revenues}, {"annual", "quarterly"})
        self.assertEqual({driver["normalized_value"] for driver in revenues}, {51100.0, 13400.0})
        self.assertEqual(len({driver["driver_id"] for driver in revenues}), 2)
        self.assertFalse(any(item["reason"] == "contradictory_values" for item in extracted["refusals"]))
        self.assertEqual(extracted["counts"]["financial_observations"], 2)
        self.assertEqual(extracted["counts"]["operating_kpis"], 0)

    def test_reported_and_constant_currency_revenue_are_separated(self):
        evidence = [
            _ev("R1", "Q4 2026 revenue of $13.4 billion."),
            _ev("C1", "Q4 2026 revenue of $13.5 billion on a constant-currency basis."),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials={}, evidence=evidence, as_of="2027-03-31")
        revenues = [driver for driver in extracted["drivers"] if driver["kind"] == "revenue" and driver["status"] != "refused"]

        self.assertEqual(len(revenues), 2)
        self.assertEqual({driver["currency_basis"] for driver in revenues}, {"reported", "constant_currency"})
        self.assertEqual({driver["normalized_value"] for driver in revenues}, {13400.0, 13500.0})
        self.assertEqual(len({driver["driver_id"] for driver in revenues}), 2)
        self.assertFalse(any(item["reason"] == "contradictory_values" for item in extracted["refusals"]))

    def test_per_unit_monetary_rates_record_scale_and_keep_the_pair_validated(self):
        extracted = _subscriber_extract()
        arpu = next(driver for driver in extracted["drivers"] if driver["kind"] == "arpu")

        self.assertEqual(arpu["status"], "validated")
        self.assertEqual(arpu["unit"], "currency/subscriber")
        self.assertEqual(arpu["value_scale"], 1.0)
        self.assertEqual(arpu["value_scale_source"], "assumed")
        self.assertEqual(arpu["normalized_unit"], "millions")
        self.assertAlmostEqual(arpu["normalized_value"], 12.5 / 1_000_000.0)
        self.assertTrue(extracted["pairs"][0]["reconciled"])

    def test_billion_million_and_explicit_scale_forms_are_metamorphically_equal(self):
        texts = {
            "R1": "$1.234 billion",
            "R2": "$1,234 million",
            "R3": "USD 1234 million",
        }

        def build(order: list[str]) -> dict:
            return _non_pair_extract([_ev(evidence_id, f"Q4 2026 revenue of {texts[evidence_id]}.") for evidence_id in order])

        forward = build(["R1", "R2", "R3"])
        reverse = build(["R3", "R2", "R1"])

        for extracted in (forward, reverse):
            revenues = [driver for driver in extracted["drivers"] if driver["kind"] == "revenue" and driver["status"] != "refused"]
            self.assertEqual(len(revenues), 1)
            self.assertAlmostEqual(revenues[0]["normalized_value"], 1234.0)
            self.assertEqual(revenues[0]["normalized_unit"], "millions")
            self.assertEqual(revenues[0]["category"], "financial_observation")
            self.assertEqual(revenues[0]["status"], "validated")
            self.assertEqual(sorted(revenues[0]["evidence_ids"]), ["R1", "R2", "R3"])
        self.assertEqual(forward["drivers"], reverse["drivers"])
        self.assertEqual(forward["counts"], reverse["counts"])
        self.assertEqual(forward["refusals"], reverse["refusals"])


# --- Milestone 7.3.6 WP-B1: expanded generic KPI vocabulary --------------------------------


def _extract_texts(texts, *, segment_financials=None, as_of="2026-06-30") -> dict:
    return extract_operating_drivers(
        classification={},
        segment_financials=segment_financials or {"consolidated_revenue": 10000.0},
        evidence=[_ev(f"K{i}", text) for i, text in enumerate(texts)],
        as_of=as_of,
    )


def _by_kind(extracted: dict, kind: str) -> list[dict]:
    return [driver for driver in extracted["drivers"] if driver["kind"] == kind and driver["status"] != "refused"]


class ExpandedKpiExtractionTests(unittest.TestCase):
    def test_streaming_and_content_kpis(self):
        extracted = _extract_texts(
            [
                "Streaming revenue was $9.5 billion for the fiscal year ended December 31, 2025.",
                "Paid memberships reached 300 million at the end of the fiscal year ended December 31, 2025.",
                "Cash content spend was $7.5 billion for the fiscal year ended December 31, 2025.",
                "Content additions totaled $6.8 billion for the fiscal year ended December 31, 2025.",
                "Content amortization was $5.2 billion for the fiscal year ended December 31, 2025.",
                "Content commitments stood at $11 billion as of December 31, 2025.",
            ]
        )
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}
        self.assertEqual(by_kind["streaming_revenue"]["value"], 9.5e9)
        self.assertEqual(by_kind["streaming_revenue"]["category"], "financial_observation")
        self.assertEqual(by_kind["members"]["value"], 300e6)
        self.assertEqual(by_kind["content_spend"]["value"], 7.5e9)
        self.assertEqual(by_kind["content_additions"]["value"], 6.8e9)
        self.assertEqual(by_kind["content_amortization"]["value"], 5.2e9)
        self.assertEqual(by_kind["content_commitments"]["value"], 11e9)
        self.assertEqual(by_kind["content_commitments"]["basis"], "point_in_time")
        # The streaming-revenue figure is not double-counted as plain revenue.
        self.assertNotIn("revenue", extracted["discovered_kinds"])
        for kind in ("content_spend", "content_additions", "content_amortization", "members"):
            self.assertEqual(by_kind[kind]["status"], "validated", kind)
            self.assertEqual(by_kind[kind]["value_scale_source"], "explicit_word" if kind != "members" else None)

    def test_subscription_software_kpis(self):
        extracted = _extract_texts(
            [
                "Annual recurring revenue (ARR) was $4.2 billion for the fiscal year ended December 31, 2025.",
                "Remaining performance obligations (RPO) were $6.1 billion as of December 31, 2025.",
                "Subscription revenue was $3.9 billion for the fiscal year ended December 31, 2025.",
                "The company had 85,000 customers at the end of the fiscal year ended December 31, 2025.",
                "Deferred revenue was $1.4 billion as of December 31, 2025.",
                "Dollar-based net retention was 115% for the fiscal year ended December 31, 2025.",
                "Sales efficiency was 85% for the fiscal year ended December 31, 2025.",
                "Gross margin was 72% for the fiscal year ended December 31, 2025.",
            ]
        )
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"] if driver["status"] != "refused"}
        self.assertEqual(by_kind["arr"]["value"], 4.2e9)
        self.assertEqual(by_kind["rpo"]["value"], 6.1e9)
        self.assertEqual(by_kind["subscription_revenue"]["value"], 3.9e9)
        self.assertEqual(by_kind["subscription_revenue"]["category"], "financial_observation")
        self.assertEqual(by_kind["customers"]["value"], 85000.0)
        self.assertEqual(by_kind["customers"]["basis"], "point_in_time")
        self.assertEqual(by_kind["deferred_revenue"]["value"], 1.4e9)
        self.assertEqual(by_kind["deferred_revenue"]["basis"], "point_in_time")
        self.assertAlmostEqual(by_kind["net_retention"]["value"], 1.15)
        self.assertAlmostEqual(by_kind["sales_efficiency"]["value"], 0.85)
        self.assertAlmostEqual(by_kind["gross_margin"]["value"], 0.72)
        self.assertNotIn("revenue", extracted["discovered_kinds"])

    def test_airline_kpis(self):
        extracted = _extract_texts(
            [
                "Available seat miles (ASM) were 250 billion for the fiscal year ended December 31, 2025.",
                "Revenue passenger miles (RPM) totaled 220 billion for the fiscal year ended December 31, 2025.",
                "Load factor was 84% for the fiscal year ended December 31, 2025.",
                "Passenger yield was $0.145 per revenue passenger mile for the fiscal year ended December 31, 2025.",
                "Revenue per available seat mile (RASM) was $0.155 for the fiscal year ended December 31, 2025.",
                "Cost per available seat mile (CASM) was $0.14 for the fiscal year ended December 31, 2025.",
                "Fuel consumption was 1.6 billion gallons for the fiscal year ended December 31, 2025.",
                "Fuel efficiency was 62 miles per gallon for the fiscal year ended December 31, 2025.",
                "Fleet commitments were $9 billion as of December 31, 2025 for aircraft purchases.",
                "Labor costs were $7.8 billion for the fiscal year ended December 31, 2025.",
            ]
        )
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}
        self.assertEqual(by_kind["available_seat_miles"]["value"], 250e9)
        self.assertEqual(by_kind["available_seat_miles"]["unit"], "seat-miles")
        self.assertEqual(by_kind["revenue_passenger_miles"]["value"], 220e9)
        self.assertAlmostEqual(by_kind["load_factor"]["value"], 0.84)
        self.assertAlmostEqual(by_kind["passenger_yield"]["value"], 0.145)
        self.assertEqual(by_kind["passenger_yield"]["unit"], "currency/passenger-mile")
        self.assertAlmostEqual(by_kind["rasm"]["value"], 0.155)
        self.assertAlmostEqual(by_kind["casm"]["value"], 0.14)
        self.assertEqual(by_kind["fuel_consumption"]["value"], 1.6e9)
        self.assertEqual(by_kind["fuel_efficiency"]["value"], 62.0)
        self.assertEqual(by_kind["fleet_commitments"]["value"], 9e9)
        self.assertEqual(by_kind["labor_cost"]["value"], 7.8e9)
        self.assertTrue(all(driver["status"] == "validated" for driver in by_kind.values()))
        # Energy KPIs, incl. abbreviated volume scales (mboe/d, mmcf/day).
        energy = _extract_texts(
            [
                "Production averaged 450 mboe/d for the fiscal year ended December 31, 2025.",
                "Production volumes were 980 mmcf per day for the fiscal year ended December 31, 2025.",
                "The realized crude price was $72 per barrel for the fiscal year ended December 31, 2025.",
                "Proved reserves were 1.2 billion barrels as of December 31, 2025.",
                "Lifting costs were $18 per boe for the fiscal year ended December 31, 2025.",
                "Refining margins were $9 per barrel for the fiscal year ended December 31, 2025.",
                "Capital expenditures (capex) were $5.5 billion for the fiscal year ended December 31, 2025.",
            ]
        )
        volumes = {driver["unit"]: driver for driver in _by_kind(energy, "volume")}
        self.assertEqual(volumes["boe/day"]["value"], 450_000.0)
        self.assertEqual(volumes["mcfe/day"]["value"], 980_000_000.0)
        self.assertEqual(_by_kind(energy, "price")[0]["value"], 72.0)
        self.assertEqual(_by_kind(energy, "price")[0]["unit"], "currency/barrel")
        self.assertEqual(_by_kind(energy, "reserves")[0]["value"], 1.2e9)
        self.assertEqual(_by_kind(energy, "lifting_cost")[0]["value"], 18.0)
        self.assertEqual(_by_kind(energy, "lifting_cost")[0]["unit"], "currency/boe")
        self.assertEqual(_by_kind(energy, "refining_margin")[0]["value"], 9.0)
        self.assertEqual(_by_kind(energy, "capex")[0]["value"], 5.5e9)

    def test_semiconductor_kpis(self):
        extracted = _extract_texts(
            [
                "The installed base reached 2.5 million units at the end of the fiscal year ended December 31, 2025.",
                "Order intake was $8.4 billion for the fiscal year ended December 31, 2025.",
                "Backlog was $3.2 billion as of December 31, 2025.",
                "Shipment volumes were 12 million units for the fiscal year ended December 31, 2025.",
                "The largest customer accounted for 22% of revenue for the fiscal year ended December 31, 2025.",
                "Production capacity was 500,000 wafers per month for the fiscal year ended December 31, 2025.",
                "Average capacity utilization was 88% for the fiscal year ended December 31, 2025.",
                "Service revenue was $1.1 billion for the fiscal year ended December 31, 2025.",
            ]
        )
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"] if driver["status"] != "refused"}
        self.assertEqual(by_kind["installed_base"]["value"], 2.5e6)
        self.assertEqual(by_kind["order_intake"]["value"], 8.4e9)
        self.assertEqual(by_kind["backlog"]["value"], 3.2e9)
        self.assertEqual(by_kind["units"]["value"], 12e6)
        self.assertNotIn("volume", extracted["discovered_kinds"])
        self.assertAlmostEqual(by_kind["customer_concentration"]["value"], 0.22)
        self.assertEqual(by_kind["capacity"]["value"], 500000.0)
        self.assertEqual(by_kind["capacity"]["unit"], "wafers/month")
        self.assertAlmostEqual(by_kind["capacity_utilization"]["value"], 0.88)
        self.assertEqual(by_kind["service_revenue"]["value"], 1.1e9)
        self.assertEqual(by_kind["service_revenue"]["category"], "financial_observation")

        bookings = _extract_texts(["Bookings were $8.9 billion for the fiscal year ended December 31, 2025."])
        self.assertEqual(_by_kind(bookings, "order_intake")[0]["value"], 8.9e9)

    def test_bank_kpis(self):
        extracted = _extract_texts(
            [
                "Net interest margin was 2.9% for the fiscal year ended December 31, 2025.",
                "Loans grew 6% year over year for the fiscal year ended December 31, 2025.",
                "Total deposits were $420 billion as of December 31, 2025.",
                "Deposits grew 4% year over year for the fiscal year ended December 31, 2025.",
                "The provision for credit losses was $1.2 billion for the fiscal year ended December 31, 2025.",
                "Loan balances were $380 billion as of December 31, 2025.",
                "The CET1 ratio was 12.5% as of December 31, 2025.",
                "Tangible book value per share was $45.20 as of December 31, 2025.",
                "Return on tangible equity (ROTE) was 14% for the fiscal year ended December 31, 2025.",
            ]
        )
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"] if driver["status"] != "refused"}
        self.assertAlmostEqual(by_kind["nim"]["value"], 0.029)
        self.assertAlmostEqual(by_kind["loan_growth"]["value"], 0.06)
        self.assertEqual(by_kind["deposits"]["value"], 420e9)
        self.assertEqual(by_kind["deposits"]["basis"], "point_in_time")
        self.assertAlmostEqual(by_kind["deposit_growth"]["value"], 0.04)
        self.assertEqual(by_kind["provision_credit_losses"]["value"], 1.2e9)
        self.assertEqual(by_kind["loan_balances"]["value"], 380e9)
        self.assertAlmostEqual(by_kind["cet1_ratio"]["value"], 0.125)
        self.assertAlmostEqual(by_kind["tangible_book_value_per_share"]["value"], 45.2)
        self.assertEqual(by_kind["tangible_book_value_per_share"]["unit"], "currency/share")
        self.assertAlmostEqual(by_kind["rote"]["value"], 0.14)
        # REIT KPIs share the same extraction path.
        reit = _extract_texts(
            [
                "Funds from operations (FFO) were $950 million for the fiscal year ended December 31, 2025.",
                "Adjusted funds from operations (AFFO) were $880 million for the fiscal year ended December 31, 2025.",
                "Same-property net operating income (NOI) was $640 million for the fiscal year ended December 31, 2025.",
                "Occupancy was 96% as of December 31, 2025.",
                "Rent escalators averaged 3% for the fiscal year ended December 31, 2025.",
                "The weighted average lease term was 7.2 years as of December 31, 2025.",
                "The largest tenant accounted for 12% of rent for the fiscal year ended December 31, 2025.",
                "The weighted average debt maturity was 5.8 years as of December 31, 2025.",
                "Maintenance capex was $45 million for the fiscal year ended December 31, 2025.",
            ]
        )
        self.assertEqual(len(_by_kind(reit, "ffo")), 1)
        self.assertEqual(_by_kind(reit, "ffo")[0]["value"], 950e6)
        self.assertEqual(_by_kind(reit, "affo")[0]["value"], 880e6)
        self.assertEqual(_by_kind(reit, "affo")[0]["accounting_basis"], "adjusted")
        self.assertEqual(_by_kind(reit, "affo")[0]["status"], "validated")
        self.assertEqual(_by_kind(reit, "same_property_noi")[0]["value"], 640e6)
        self.assertAlmostEqual(_by_kind(reit, "rent_escalator")[0]["value"], 0.03)
        self.assertEqual(_by_kind(reit, "weighted_average_lease_term")[0]["value"], 7.2)
        self.assertEqual(_by_kind(reit, "weighted_average_lease_term")[0]["unit"], "years")
        self.assertAlmostEqual(_by_kind(reit, "tenant_concentration")[0]["value"], 0.12)
        self.assertEqual(_by_kind(reit, "weighted_average_debt_maturity")[0]["value"], 5.8)
        self.assertEqual(_by_kind(reit, "maintenance_capex")[0]["value"], 45e6)
        self.assertNotIn("capex", reit["discovered_kinds"])

    def test_ambiguous_acronyms_without_numeric_anchor_are_not_discovered(self):
        extracted = _extract_texts(
            [
                "The company discussed ASMCC and RPMFG margin outlooks in general terms for 2025.",
                "FFO was discussed qualitatively for the fiscal year ended December 31, 2025.",
                "Management mentioned ROTE and CET1 targets without stating figures for 2025.",
            ]
        )
        self.assertFalse(extracted["available"])
        self.assertEqual(extracted["drivers"], [])
        searched = " ".join(extracted["limitations"] + [str(item.get("detail")) for item in extracted["refusals"]])
        self.assertIn("available seat miles", searched)
        self.assertIn("same-property NOI", searched)
        self.assertIn("tangible book", searched)

    def test_gaap_vs_adjusted_definitions_are_separate_and_disclosed(self):
        extracted = _extract_texts(
            [
                "GAAP operating margin was 20% for the fiscal year ended December 31, 2025.",
                "Adjusted operating margin was 24% for the fiscal year ended December 31, 2025.",
            ]
        )
        margins = _by_kind(extracted, "operating_margin")
        self.assertEqual(len(margins), 2)
        self.assertEqual({driver["accounting_basis"] for driver in margins}, {"gaap", "adjusted"})
        self.assertEqual(len({driver["driver_id"] for driver in margins}), 2)
        by_basis = {driver["accounting_basis"]: driver for driver in margins}
        self.assertEqual(by_basis["gaap"]["status"], "validated")
        self.assertAlmostEqual(by_basis["gaap"]["value"], 0.20)
        self.assertEqual(by_basis["adjusted"]["status"], "partial")
        self.assertAlmostEqual(by_basis["adjusted"]["value"], 0.24)
        self.assertTrue(any("definition/basis change disclosed" in item for item in extracted["limitations"]))
        self.assertTrue(any("definition/basis" in item for item in by_basis["adjusted"]["limitations"]))


class StructuredGuidanceForecastTests(unittest.TestCase):
    def _base_drivers(self) -> dict:
        return _extract_texts(["Revenue was $10 billion for the fiscal year ended December 31, 2025."])

    def _history(self, currency="USD") -> list[dict]:
        return [
            {"period_end": "2025-12-31", "revenue": 1e9, "currency": currency},
            {"period_end": "2024-12-31", "revenue": 9e8, "currency": currency},
        ]

    def _assumptions(self) -> list[dict]:
        return [
            {"assumption_id": "g", "metric": "revenue_growth", "values": [0.05, 0.05, 0.05], "provenance": "ai", "evidence_ids": ["A1"]},
            {"assumption_id": "m", "metric": "ebit_margin", "values": [0.18, 0.18, 0.18], "provenance": "ai", "evidence_ids": ["A2"]},
        ]

    def test_by_metric_growth_and_margin_apply_once(self):
        guidance = {
            "by_metric": {
                "revenue_growth": {"period": "FY2026", "next_period_low": 0.10, "next_period_high": 0.14, "midpoint": 0.12, "unit": "pct", "currency": "USD", "evidence_ids": ["G1"]},
                "operating_margin": {"period": "FY2026", "next_period_low": 0.22, "next_period_high": 0.26, "midpoint": 0.24, "unit": "pct", "currency": "USD", "evidence_ids": ["G2"]},
            },
            "commitments": [{"metric": "revenue_growth", "period": "FY2026", "low": 0.10, "high": 0.14, "midpoint": 0.12, "unit": "pct", "currency": "USD", "source_evidence_ids": ["G1"]}],
        }
        forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=3, forward_guidance=guidance)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["basis_kind"], "structured_guidance")
        self.assertEqual(forecast["source_kind"], "structured_guidance")
        self.assertEqual(forecast["confidence"], "medium")
        self.assertEqual(forecast["revenue_growth"], [0.12, 0.075, 0.0525])
        self.assertEqual(forecast["operating_margin"], [0.24, 0.24, 0.24])
        self.assertEqual(forecast["ebit_margin"], [0.24, 0.24, 0.24])
        self.assertEqual(forecast["margin_basis_kind"], "structured_guidance")
        self.assertEqual(forecast["provenance"]["margin"]["evidence_ids"], ["G2"])
        self.assertTrue(any("applies to forecast year 2026 only" in item or "damp" in item for item in forecast["limitations"]))

        rows, meta = apply_driver_forecast(assumptions=self._assumptions(), driver_forecast=forecast)
        self.assertTrue(meta["applied"])
        self.assertEqual(meta["applied_metrics"], ["revenue_growth", "ebit_margin"])
        self.assertEqual(rows[0]["values"], [0.12, 0.075, 0.0525])
        self.assertEqual(rows[1]["values"], [0.24, 0.24, 0.24])
        self.assertEqual(meta["margin_prior_values"], [0.18, 0.18, 0.18])
        rows2, meta2 = apply_driver_forecast(assumptions=rows, driver_forecast=forecast)
        self.assertFalse(meta2["applied"])
        self.assertTrue(meta2["already_applied"])
        self.assertTrue(meta2["margin_already_applied"])
        self.assertEqual(rows2[0]["values"], [0.12, 0.075, 0.0525])
        self.assertEqual(rows2[1]["values"], [0.24, 0.24, 0.24])

    def test_commitment_range_midpoint_and_nested_management_guidance(self):
        guidance = {"management_guidance": {"forward_guidance": {"revenue_growth": {"period": "FY2026", "low": 0.08, "high": 0.12, "unit": "pct", "currency": "USD", "source_evidence_ids": ["M1"]}}}}
        forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, management_guidance=guidance)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [0.10, 0.065])
        self.assertEqual(forecast["evidence_ids"], ["M1"])

    def test_revenue_level_guidance_conversion_and_currency_refusal(self):
        guidance = {"by_metric": {"revenue": {"period": "FY2026", "next_period_low": 1.1, "next_period_high": 1.2, "midpoint": 1.15, "unit": "bn", "currency": "USD", "evidence_ids": ["G3"]}}}
        forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=guidance)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [0.15, 0.09])
        self.assertEqual(forecast["provenance"]["revenue"]["growth_kind"], "revenue_level_guidance")

        mismatched = {"by_metric": {"revenue": {"period": "FY2026", "midpoint": 1.15, "unit": "bn", "currency": "EUR", "evidence_ids": ["G3"]}}}
        refused = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=mismatched)
        self.assertFalse(refused["available"])
        self.assertIn("forward_path_currency_mismatch", {item["reason"] for item in refused["refusals"]})

        # History expressed in millions (1000 = $1bn) reconciles to the absolute guidance level.
        scaled_history = [{"period_end": "2025-12-31", "revenue": 1000.0, "currency": "USD"}]
        scaled = propose_driver_forecast(drivers=self._base_drivers(), history=scaled_history, horizon=2, forward_guidance=guidance)
        self.assertTrue(scaled["available"])
        self.assertEqual(scaled["revenue_growth"], [0.15, 0.09])
        self.assertTrue(any("scale-reconciled" in item for item in scaled["limitations"]))

    def test_historical_commitments_do_not_block_pending_forward_guidance(self):
        guidance = {
            "commitments": [
                {"metric": "revenue_growth", "period": "FY2024", "midpoint": 0.30, "unit": "pct", "status": "met", "source_evidence_ids": ["H1"]},
                {"metric": "revenue_growth", "period": "FY2025", "midpoint": 0.25, "unit": "pct", "status": "met", "source_evidence_ids": ["H2"]},
                {"metric": "revenue_growth", "period": "FY2026", "midpoint": 0.12, "unit": "pct", "status": "pending", "source_evidence_ids": ["P1"]},
            ]
        }
        forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=guidance)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [0.12, 0.075])
        self.assertEqual(forecast["evidence_ids"], ["P1"])

    def test_incomparable_guidance_is_refused(self):
        cases = [
            (
                {"by_metric": {"revenue_growth": {"period": "FY2026", "midpoint": 0.12, "unit": "pct", "accounting_basis": "adjusted", "evidence_ids": ["G1"]}}},
                "guidance_basis_incomparable",
            ),
            (
                {
                    "commitments": [
                        {
                            "metric": "revenue_growth",
                            "period": "FY2026",
                            "low": 0.10,
                            "high": None,
                            "midpoint": None,
                            "unit": "pct",
                            "bound": "min",
                            "directional": True,
                            "source_evidence_ids": ["G1"],
                        }
                    ]
                },
                "guidance_range_one_sided",
            ),
            (
                {"by_metric": {"revenue_growth": {"period": "FY2025", "midpoint": 0.12, "unit": "pct", "evidence_ids": ["G1"]}}},
                "guidance_period_misaligned",
            ),
            (
                {"commitments": [{"metric": "revenue_growth", "period": "Q1 2026", "midpoint": 0.12, "unit": "pct", "source_evidence_ids": ["G1"]}]},
                "guidance_period_quarterly",
            ),
            (
                {
                    "by_metric": {"revenue_growth": {"period": "FY2026", "midpoint": 0.12, "unit": "pct", "evidence_ids": ["G1"]}},
                    "commitments": [{"metric": "revenue_growth", "period": "FY2026", "midpoint": 0.20, "unit": "pct", "source_evidence_ids": ["G9"]}],
                },
                "ambiguous_forward_path",
            ),
        ]
        for guidance, reason in cases:
            with self.subTest(reason=reason):
                forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=guidance)
                self.assertFalse(forecast["available"])
                self.assertIn(reason, {item["reason"] for item in forecast["refusals"]})

    def test_gross_margin_guidance_never_becomes_ebit_margin(self):
        guidance = {
            "revenue_growth": {"status": "validated", "source": "outlook", "values": [0.10, 0.10]},
            "by_metric": {"gross_margin": {"period": "FY2026", "midpoint": 0.60, "unit": "pct", "evidence_ids": ["GM1"]}},
        }
        forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=guidance)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["operating_margin"], [])
        self.assertIsNone(forecast["margin_basis_kind"])
        assumptions = [
            {"assumption_id": "g", "metric": "revenue_growth", "values": [0.05, 0.05], "provenance": "ai"},
            {"assumption_id": "m", "metric": "ebit_margin", "values": [0.18, 0.18], "provenance": "ai"},
        ]
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=forecast)
        self.assertEqual(meta["applied_metrics"], ["revenue_growth"])
        self.assertEqual(rows[1]["values"], [0.18, 0.18])
        # Contrast: legacy operating-margin guidance does map to ebit margin.
        legacy = propose_driver_forecast(
            drivers=self._base_drivers(),
            history=self._history(),
            horizon=2,
            forward_guidance={
                "revenue_growth": {"status": "validated", "source": "outlook", "values": [0.10, 0.10]},
                "operating_margin": {"status": "validated", "source": "margin outlook", "values": [0.25, 0.26]},
            },
        )
        self.assertEqual(legacy["operating_margin"], [0.25, 0.26])
        self.assertEqual(legacy["margin_basis_kind"], "guidance")
        self.assertEqual(legacy["margin_confidence"], "high")
        # A margin forecast without an ebit-margin row refuses only the margin.
        margin_guidance = {
            "by_metric": {
                "revenue_growth": {"period": "FY2026", "midpoint": 0.12, "unit": "pct", "evidence_ids": ["G1"]},
                "operating_margin": {"period": "FY2026", "midpoint": 0.24, "unit": "pct", "evidence_ids": ["G2"]},
            }
        }
        margin_forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=margin_guidance)
        margin_assumptions = [row for row in self._assumptions() if row["metric"] == "revenue_growth"]
        margin_assumptions[0]["values"] = [0.05, 0.05]
        mrows, mmeta = apply_driver_forecast(assumptions=margin_assumptions, driver_forecast=margin_forecast)
        self.assertTrue(mmeta["applied"])
        self.assertEqual(mmeta["applied_metrics"], ["revenue_growth"])
        self.assertTrue(mmeta["margin_refused"])
        self.assertIn("ebit_margin_assumption_row_missing", mmeta["reasons"])
        self.assertEqual(mrows[0]["values"], [0.12, 0.075])

    def test_segment_guidance_weighting_and_incomplete_coverage(self):
        segment_financials = _segments(
            {"name": "Streaming", "revenue": 600.0, "currency": "USD"},
            {"name": "Devices", "revenue": 400.0, "currency": "USD"},
            consolidated=1000.0,
        )
        drivers = _extract_texts(["Revenue was $1 billion for the fiscal year ended December 31, 2025."], segment_financials=segment_financials)
        guidance = {
            "by_metric": {
                "streaming_revenue_growth": {"period": "FY2026", "midpoint": 0.20, "unit": "pct", "currency": "USD", "evidence_ids": ["GS"]},
                "devices_revenue_growth": {"period": "FY2026", "midpoint": 0.05, "unit": "pct", "currency": "USD", "evidence_ids": ["GD"]},
            }
        }
        forecast = propose_driver_forecast(drivers=drivers, history=self._history(), horizon=2, forward_guidance=guidance)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["basis_kind"], "segment_guidance")
        self.assertEqual(forecast["revenue_growth"], [0.14, 0.14])

        partial = {"by_metric": {"streaming_revenue_growth": {"period": "FY2026", "midpoint": 0.20, "unit": "pct", "evidence_ids": ["GS"]}}}
        refused = propose_driver_forecast(drivers=drivers, history=self._history(), horizon=2, forward_guidance=partial)
        self.assertFalse(refused["available"])
        self.assertIn("segment_guidance_coverage_incomplete", {item["reason"] for item in refused["refusals"]})

    def test_kpi_growth_combination_and_arr_proxy(self):
        combo = {
            "by_metric": {
                "subscribers_growth": {"period": "FY2026", "midpoint": 0.10, "unit": "pct", "evidence_ids": ["K1"]},
                "price_growth": {"period": "FY2026", "midpoint": 0.05, "unit": "pct", "evidence_ids": ["K2"]},
            }
        }
        forecast = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=combo)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [0.155, 0.155])

        volume_only = {"by_metric": {"subscribers_growth": {"period": "FY2026", "midpoint": 0.10, "unit": "pct", "evidence_ids": ["K1"]}}}
        refused = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=volume_only)
        self.assertFalse(refused["available"])
        self.assertIn("kpi_growth_incomplete", {item["reason"] for item in refused["refusals"]})

        arr_proxy = {"by_metric": {"arr_growth": {"period": "FY2026", "midpoint": 0.18, "unit": "pct", "evidence_ids": ["KA"]}}}
        proxied = propose_driver_forecast(drivers=self._base_drivers(), history=self._history(), horizon=2, forward_guidance=arr_proxy)
        self.assertTrue(proxied["available"])
        self.assertEqual(proxied["revenue_growth"], [0.18, 0.18])
        self.assertEqual(proxied["confidence"], "low")
        self.assertTrue(any("proxy" in item for item in proxied["limitations"]))


class DriverTrendForecastTests(unittest.TestCase):
    def _history(self) -> list[dict]:
        return [{"period_end": "2025-12-31", "revenue": 1e9, "currency": "USD"}]

    def test_revenue_growth_trend_is_damped_and_low_confidence(self):
        drivers = _extract_texts(
            [
                "Revenue grew 18% year over year for the fiscal year ended December 31, 2024.",
                "Revenue grew 12% year over year for the fiscal year ended December 31, 2025.",
            ]
        )
        forecast = propose_driver_forecast(drivers=drivers, history=self._history(), horizon=3)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["basis_kind"], "driver_trend")
        self.assertEqual(forecast["confidence"], "low")
        self.assertEqual(forecast["revenue_growth"], [0.135, 0.1425, 0.14625])
        self.assertEqual(forecast["provenance"]["revenue"]["observed_growths"], [0.18, 0.12])
        self.assertEqual(forecast["provenance"]["revenue"]["periods"], ["2024-12-31", "2025-12-31"])

    def test_paired_factor_and_arr_level_trends(self):
        drivers = _extract_texts(
            [
                "Ending paid subscribers were 40 million as of December 31, 2024.",
                "Ending paid subscribers were 44 million as of December 31, 2025.",
                "Average revenue per user was $10.00 for the year ended December 31, 2024.",
                "Average revenue per user was $11.00 for the year ended December 31, 2025.",
            ]
        )
        forecast = propose_driver_forecast(drivers=drivers, history=self._history(), horizon=2)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["basis_kind"], "driver_trend")
        self.assertEqual(forecast["revenue_growth"], [0.1575, 0.1575])
        self.assertEqual(forecast["provenance"]["revenue"]["kind"], "subscribersxarpu")

        arr_drivers = _extract_texts(
            [
                "Annual recurring revenue (ARR) was $3.0 billion for the fiscal year ended December 31, 2024.",
                "Annual recurring revenue (ARR) was $3.6 billion for the fiscal year ended December 31, 2025.",
            ]
        )
        arr_forecast = propose_driver_forecast(drivers=arr_drivers, history=self._history(), horizon=2)
        self.assertTrue(arr_forecast["available"])
        self.assertEqual(arr_forecast["revenue_growth"], [0.15, 0.15])

    def test_margin_trend_only_forecast_and_apply(self):
        drivers = _extract_texts(
            [
                "Operating margin was 20% for the fiscal year ended December 31, 2024.",
                "Operating margin was 24% for the fiscal year ended December 31, 2025.",
            ]
        )
        forecast = propose_driver_forecast(drivers=drivers, history=self._history(), horizon=2)
        self.assertTrue(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [])
        self.assertEqual(forecast["operating_margin"], [0.23, 0.225])
        self.assertEqual(forecast["margin_basis_kind"], "driver_trend")
        self.assertEqual(forecast["margin_confidence"], "low")

        assumptions = [
            {"assumption_id": "g", "metric": "revenue_growth", "values": [0.05, 0.05], "provenance": "ai"},
            {"assumption_id": "m", "metric": "ebit_margin", "values": [0.18, 0.18], "provenance": "ai"},
        ]
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=forecast)
        self.assertEqual(meta["applied_metrics"], ["ebit_margin"])
        self.assertEqual(rows[0]["values"], [0.05, 0.05])
        self.assertEqual(rows[1]["values"], [0.23, 0.225])

    def test_insufficient_and_mixed_definition_trends_are_refused(self):
        single = _extract_texts(["Revenue grew 12% year over year for the fiscal year ended December 31, 2025."])
        forecast = propose_driver_forecast(drivers=single, history=self._history(), horizon=2)
        self.assertFalse(forecast["available"])
        self.assertIn("insufficient_driver_trend_evidence", {item["reason"] for item in forecast["refusals"]})

        mixed = _extract_texts(
            [
                "GAAP revenue grew 15% year over year for the fiscal year ended December 31, 2024.",
                "Adjusted revenue grew 11% year over year for the fiscal year ended December 31, 2025.",
            ]
        )
        mixed_forecast = propose_driver_forecast(drivers=mixed, history=self._history(), horizon=2)
        self.assertFalse(mixed_forecast["available"])
        self.assertTrue(any("definition/basis change disclosed" in item for item in mixed["limitations"]))

        quarterly = _extract_texts(
            [
                "Revenue grew 10% year over year in Q4 2025.",
                "Revenue grew 12% year over year in Q1 2026.",
            ]
        )
        quarterly_forecast = propose_driver_forecast(drivers=quarterly, history=self._history(), horizon=2)
        self.assertFalse(quarterly_forecast["available"])
        # Invalid (incomparable-basis) guidance also blocks the trend fallback entirely.
        trend_drivers = _extract_texts(
            [
                "Revenue grew 18% year over year for the fiscal year ended December 31, 2024.",
                "Revenue grew 12% year over year for the fiscal year ended December 31, 2025.",
            ]
        )
        guidance = {"by_metric": {"revenue_growth": {"period": "FY2026", "midpoint": 0.12, "unit": "pct", "accounting_basis": "adjusted", "evidence_ids": ["G1"]}}}
        blocked = propose_driver_forecast(drivers=trend_drivers, history=self._history(), horizon=2, forward_guidance=guidance)
        self.assertFalse(blocked["available"])
        self.assertIn("guidance_basis_incomparable", {item["reason"] for item in blocked["refusals"]})


# --- WP3: generic driver kinds and business-driver assessment -------------------------------


def _extract_snippets(texts) -> dict:
    return extract_operating_drivers(
        classification={},
        segment_financials={},
        evidence=[_ev(f"W{i}", text) for i, text in enumerate(texts)],
        as_of="2026-06-30",
    )


def _only_driver(extracted: dict, kind: str) -> dict:
    matches = [driver for driver in extracted["drivers"] if driver["kind"] == kind]
    assert len(matches) == 1, matches
    return matches[0]


class NewDriverKindExtractionTests(unittest.TestCase):
    def test_gross_retention_and_renewal_rate_require_percent(self):
        valid = {
            "Gross retention was 92% for the fiscal year ended December 31, 2025.": ("gross_retention", 0.92),
            "Dollar-based gross revenue retention was 91% for the fiscal year ended December 31, 2025.": ("gross_retention", 0.91),
            "The renewal rate was 88% for the fiscal year ended December 31, 2025.": ("renewal_rate", 0.88),
            "Subscription renewal rates were 86% for the fiscal year ended December 31, 2025.": ("renewal_rate", 0.86),
            "Customers renewed at a rate of 87% for the fiscal year ended December 31, 2025.": ("renewal_rate", 0.87),
        }
        for text, (kind, expected) in valid.items():
            with self.subTest(text=text):
                driver = _only_driver(_extract_snippets([text]), kind)
                self.assertEqual(driver["status"], "validated")
                self.assertAlmostEqual(driver["value"], expected)
                self.assertEqual(driver["unit"], "fraction")
                self.assertEqual(driver["period_end"], "2025-12-31")

        for text, kind in [
            ("Gross retention was discussed for the fiscal year ended December 31, 2025.", "gross_retention"),
            ("GRR improved in the fiscal year ended December 31, 2025.", "gross_retention"),
            ("Gross retention was 92 for the fiscal year ended December 31, 2025.", "gross_retention"),
            ("The renewal rate was discussed without figures for 2025.", "renewal_rate"),
            ("Renewal rate 88 was mentioned for 2025.", "renewal_rate"),
        ]:
            with self.subTest(text=text):
                extracted = _extract_snippets([text])
                self.assertNotIn(kind, extracted["discovered_kinds"])
                self.assertEqual([driver for driver in extracted["drivers"] if driver["kind"] == kind], [])

        # Gross retention is a fraction bounded by 1, unlike net retention.
        over = _extract_snippets(["Gross retention was 105% for the fiscal year ended December 31, 2025."])
        driver = _only_driver(over, "gross_retention")
        self.assertEqual(driver["status"], "refused")
        self.assertIsNone(driver["value"])
        self.assertTrue(any(item["reason"] == "fraction_out_of_range" for item in over["refusals"]))

    def test_paid_seats_are_stock_counts_requiring_paid_context(self):
        ending = _only_driver(
            _extract_snippets(["Ending paid seats were 5.2 million as of December 31, 2025."]),
            "paid_seats",
        )
        self.assertEqual(ending["status"], "validated")
        self.assertEqual(ending["value"], 5.2e6)
        self.assertEqual(ending["unit"], "paid_seats")
        self.assertEqual(ending["basis"], "point_in_time")

        count_first = _only_driver(
            _extract_snippets(["The company had 5.2 million paid seats at the end of the fiscal year ended December 31, 2025."]),
            "paid_seats",
        )
        self.assertEqual(count_first["value"], 5.2e6)
        self.assertEqual(count_first["basis"], "point_in_time")

        average = _only_driver(
            _extract_snippets(["Average paid seats were 4.9 million for the fiscal year ended December 31, 2025."]),
            "paid_seats",
        )
        self.assertEqual(average["value"], 4.9e6)
        self.assertEqual(average["basis"], "average")

        for text in [
            "Paid seats grew during the fiscal year ended December 31, 2025.",
            "The aircraft had 180 seats as of December 31, 2025.",
            "Seats were 180 as of December 31, 2025.",
        ]:
            with self.subTest(text=text):
                self.assertNotIn("paid_seats", _extract_snippets([text])["discovered_kinds"])

    def test_customer_acquisition_cost_requires_currency(self):
        for text in [
            "Customer acquisition cost was $450 per customer for the fiscal year ended December 31, 2025.",
            "Customer acquisition costs were $450 per customer for the fiscal year ended December 31, 2025.",
            "CAC was $475 for the fiscal year ended December 31, 2025.",
            "CAC per customer was $475 for the fiscal year ended December 31, 2025.",
        ]:
            with self.subTest(text=text):
                driver = _only_driver(_extract_snippets([text]), "customer_acquisition_cost")
                self.assertEqual(driver["status"], "validated")
                self.assertEqual(driver["currency"], "USD")
                self.assertEqual(driver["unit"], "currency/customer")
                self.assertIn(driver["value"], {450.0, 475.0})

        for text in [
            "CAC fell during the fiscal year ended December 31, 2025.",
            "Customer acquisition cost was 450 for the fiscal year ended December 31, 2025.",
            "Customer acquisition cost improved for 2025.",
        ]:
            with self.subTest(text=text):
                self.assertNotIn("customer_acquisition_cost", _extract_snippets([text])["discovered_kinds"])

    def test_contract_duration_requires_years_and_contract_context(self):
        valid = {
            "The average contract duration was 3.5 years as of December 31, 2025.": 3.5,
            "Contract durations averaged 3.5 years for the fiscal year ended December 31, 2025.": 3.5,
            "Customers signed 4-year contracts during the fiscal year ended December 31, 2025.": 4.0,
            "The weighted average contract term was 5 years as of December 31, 2025.": 5.0,
        }
        for text, expected in valid.items():
            with self.subTest(text=text):
                driver = _only_driver(_extract_snippets([text]), "contract_duration")
                self.assertEqual(driver["status"], "validated")
                self.assertEqual(driver["value"], expected)
                self.assertEqual(driver["unit"], "years")

        for text in [
            "Contract duration improved during the fiscal year ended December 31, 2025.",
            "The average contract duration was 3 as of December 31, 2025.",
            "Terms lasted 3 years as of December 31, 2025.",
        ]:
            with self.subTest(text=text):
                self.assertNotIn("contract_duration", _extract_snippets([text])["discovered_kinds"])
        # A lease term is a distinct kind and is not relabelled as contract duration.
        lease = _extract_snippets(["The weighted average lease term was 7.2 years as of December 31, 2025."])
        self.assertNotIn("contract_duration", lease["discovered_kinds"])

    def test_ai_revenue_and_share_are_level_and_fraction_kinds(self):
        revenue = _only_driver(
            _extract_snippets(["AI revenue was $2.1 billion for the fiscal year ended December 31, 2025."]),
            "ai_revenue",
        )
        self.assertEqual(revenue["status"], "validated")
        self.assertEqual(revenue["value"], 2.1e9)
        self.assertEqual(revenue["currency"], "USD")
        self.assertEqual(revenue["unit"], "currency")
        self.assertEqual(revenue["category"], "financial_observation")
        self.assertEqual(revenue["value_scale"], 1e9)
        self.assertEqual(revenue["value_scale_source"], "explicit_word")
        self.assertAlmostEqual(revenue["normalized_value"], 2100.0)

        from_ai = _only_driver(
            _extract_snippets(["Revenue from AI was $2.1 billion for the fiscal year ended December 31, 2025."]),
            "ai_revenue",
        )
        self.assertEqual(from_ai["value"], 2.1e9)
        # The AI revenue figure is not double-counted as plain revenue.
        self.assertNotIn("revenue", _extract_snippets(["AI revenue was $2.1 billion for the fiscal year ended December 31, 2025."])["discovered_kinds"])

        for text in [
            "AI revenue share was 15% for the fiscal year ended December 31, 2025.",
            "AI revenue represented 15% of total revenue for the fiscal year ended December 31, 2025.",
            "Share of revenue from AI was 15% for the fiscal year ended December 31, 2025.",
        ]:
            with self.subTest(text=text):
                share = _only_driver(_extract_snippets([text]), "ai_revenue_share")
                self.assertEqual(share["status"], "validated")
                self.assertAlmostEqual(share["value"], 0.15)
                self.assertEqual(share["unit"], "fraction")

        for text, kind in [
            ("AI revenue grew strongly in 2025.", "ai_revenue"),
            ("AI revenue was 2.1 billion for the fiscal year ended December 31, 2025.", "ai_revenue"),
            ("AI revenue share rose in 2025.", "ai_revenue_share"),
            ("AI revenue share was 15 for the fiscal year ended December 31, 2025.", "ai_revenue_share"),
        ]:
            with self.subTest(text=text):
                self.assertNotIn(kind, _extract_snippets([text])["discovered_kinds"])


class BusinessDriverAssessmentTests(unittest.TestCase):
    def _assess(self, texts, **kwargs) -> dict:
        return build_business_driver_assessment(_extract_snippets(texts), **kwargs)

    def _row(self, assessment: dict, driver: str) -> dict:
        return next(row for row in assessment["rows"] if row["driver"] == driver)

    def test_evidence_based_rows_have_fixed_order_and_relevance_mapping(self):
        assessment = self._assess(
            [
                "Ending paid subscribers were 40 million as of December 31, 2024.",
                "Ending paid subscribers were 44 million as of December 31, 2025.",
                "Gross retention was 90% for the fiscal year ended December 31, 2024.",
                "Gross retention was 92% for the fiscal year ended December 31, 2025.",
                "AI revenue was $1.0 billion for the fiscal year ended December 31, 2024.",
                "AI revenue was $2.0 billion for the fiscal year ended December 31, 2025.",
            ]
        )

        self.assertTrue(assessment["available"])
        self.assertEqual(
            [row["driver"] for row in assessment["rows"]],
            ["customer_growth", "pricing", "retention", "ai_monetization", "ai_servicing_cost", "growth_efficiency"],
        )
        customers = self._row(assessment, "customer_growth")
        self.assertEqual(customers["status"], "evidence_based")
        self.assertEqual(customers["confidence"], "evidence_based")
        self.assertEqual(customers["current_direction"], "improving")
        self.assertEqual(customers["forecast_relevance"], "revenue_volume")
        self.assertEqual(customers["linked_assumption"], "revenue_growth")
        self.assertIn("2 observation(s)", customers["historical_evidence"])
        self.assertIn("2024-12-31..2025-12-31", customers["historical_evidence"])
        self.assertEqual(customers["evidence_ids"], ["W0", "W1"])
        self.assertEqual(customers["mitigations"], [])

        retention = self._row(assessment, "retention")
        self.assertEqual((retention["status"], retention["current_direction"]), ("evidence_based", "improving"))
        self.assertEqual(retention["forecast_relevance"], "recurring_revenue_durability")

        ai = self._row(assessment, "ai_monetization")
        self.assertEqual((ai["status"], ai["current_direction"]), ("evidence_based", "improving"))
        self.assertEqual(ai["forecast_relevance"], "incremental_revenue")

        pricing = self._row(assessment, "pricing")
        self.assertEqual((pricing["status"], pricing["confidence"], pricing["current_direction"]), ("unknown", "explicit_unknown", "unknown"))
        self.assertEqual(pricing["evidence_ids"], [])
        self.assertTrue(pricing["mitigations"])
        self.assertEqual(assessment["counts"]["evidence_based"], 3)
        self.assertEqual(assessment["counts"]["unknown"], 3)
        self.assertEqual(assessment["counts"]["improving"], 3)

    def test_undisclosed_metrics_are_explicit_unknown_rows_not_zero_or_omitted(self):
        assessment = build_business_driver_assessment({})

        self.assertFalse(assessment["available"])
        self.assertEqual(len(assessment["rows"]), 6)
        for row in assessment["rows"]:
            with self.subTest(driver=row["driver"]):
                self.assertEqual(row["status"], "unknown")
                self.assertEqual(row["confidence"], "explicit_unknown")
                self.assertEqual(row["current_direction"], "unknown")
                self.assertEqual(row["evidence_ids"], [])
                self.assertIn("not zero", row["historical_evidence"])
                self.assertTrue(row["mitigations"])
        self.assertEqual(assessment["counts"]["unknown"], 6)
        self.assertTrue(any("customer_growth" in item for item in assessment["limitations"]))
        self.assertTrue(any("retention" in item for item in assessment["limitations"]))

    def test_arr_rpo_and_deferred_revenue_are_proxy_limited_not_retention_proof(self):
        assessment = self._assess(
            [
                "Annual recurring revenue (ARR) was $3.0 billion for the fiscal year ended December 31, 2024.",
                "Annual recurring revenue (ARR) was $3.6 billion for the fiscal year ended December 31, 2025.",
                "Remaining performance obligations (RPO) were $6.1 billion as of December 31, 2025.",
            ]
        )

        retention = self._row(assessment, "retention")
        self.assertEqual(retention["status"], "proxy_limited")
        self.assertEqual(retention["confidence"], "explicit_unknown")
        self.assertEqual(retention["current_direction"], "unknown")
        self.assertEqual(retention["linked_assumption"], "revenue_growth")
        self.assertIn("arr: 2 observation(s)", retention["historical_evidence"])
        self.assertIn("not proof of retention", retention["historical_evidence"])
        self.assertTrue(any("not proof of retention" in item for item in retention["mitigations"]))
        self.assertTrue(any("not proof of retention" in item for item in assessment["limitations"]))
        self.assertEqual(retention["evidence_ids"], ["W0", "W1", "W2"])
        self.assertEqual(assessment["counts"]["proxy_limited"], 1)
        self.assertTrue(assessment["available"])

    def test_direction_never_mixes_accounting_bases_or_period_types(self):
        mixed_basis = self._assess(
            [
                "GAAP gross retention was 90% for the fiscal year ended December 31, 2024.",
                "Adjusted gross retention was 95% for the fiscal year ended December 31, 2025.",
            ]
        )
        retention = self._row(mixed_basis, "retention")
        self.assertEqual(retention["status"], "evidence_based")
        self.assertEqual(retention["current_direction"], "unknown")
        self.assertTrue(any("GAAP/non-GAAP" in item for item in mixed_basis["limitations"]))

        mixed_periods = self._assess(
            [
                "Gross retention was 90% for the fiscal year ended December 31, 2024.",
                "Gross retention was 95% in Q4 2025.",
            ]
        )
        retention = self._row(mixed_periods, "retention")
        self.assertEqual(retention["status"], "evidence_based")
        self.assertEqual(retention["current_direction"], "unknown")

        single = self._assess(["Ending paid subscribers were 44 million as of December 31, 2025."])
        customers = self._row(single, "customer_growth")
        self.assertEqual((customers["status"], customers["current_direction"]), ("evidence_based", "unknown"))

        stable = self._assess(
            [
                "Ending paid subscribers were 44 million as of December 31, 2024.",
                "Ending paid subscribers were 44 million as of December 31, 2025.",
            ]
        )
        self.assertEqual(self._row(stable, "customer_growth")["current_direction"], "stable")

    def test_cac_decline_and_arpu_increase_directions(self):
        assessment = self._assess(
            [
                "Customer acquisition cost was $500 per customer for the fiscal year ended December 31, 2024.",
                "Customer acquisition cost was $450 per customer for the fiscal year ended December 31, 2025.",
                "Average revenue per user was $10.00 for the year ended December 31, 2024.",
                "Average revenue per user was $11.00 for the year ended December 31, 2025.",
            ]
        )
        efficiency = self._row(assessment, "growth_efficiency")
        self.assertEqual((efficiency["status"], efficiency["current_direction"]), ("evidence_based", "improving"))
        pricing = self._row(assessment, "pricing")
        self.assertEqual((pricing["status"], pricing["current_direction"]), ("evidence_based", "improving"))
        self.assertEqual(pricing["forecast_relevance"], "revenue_per_customer")

    def test_paid_seats_and_contract_duration_map_to_growth_and_retention(self):
        assessment = self._assess(
            [
                "Ending paid seats were 4.8 million as of December 31, 2024.",
                "Ending paid seats were 5.2 million as of December 31, 2025.",
                "The average contract duration was 3.0 years as of December 31, 2024.",
                "The average contract duration was 3.5 years as of December 31, 2025.",
            ]
        )
        customers = self._row(assessment, "customer_growth")
        self.assertEqual((customers["status"], customers["current_direction"]), ("evidence_based", "improving"))
        self.assertIn("paid_seats: 2 observation(s)", customers["historical_evidence"])
        retention = self._row(assessment, "retention")
        self.assertEqual((retention["status"], retention["current_direction"]), ("evidence_based", "improving"))
        self.assertIn("contract_duration: 2 observation(s)", retention["historical_evidence"])

    def test_ai_servicing_cost_unknown_with_ai_topic_and_evidence_based_with_cost_kind(self):
        assessment = build_business_driver_assessment(
            {},
            evidence=[{"evidence_id": "AI1", "text": "Management discussed AI monetization and AI infrastructure servicing costs without figures."}],
        )
        servicing = self._row(assessment, "ai_servicing_cost")
        self.assertEqual((servicing["status"], servicing["confidence"]), ("unknown", "explicit_unknown"))
        self.assertEqual(servicing["forecast_relevance"], "gross_margin")
        self.assertEqual(servicing["linked_assumption"], "ebit_margin")
        self.assertIn("AI is referenced", servicing["historical_evidence"])
        self.assertTrue(any("gross-margin" in item for item in servicing["mitigations"]))

        def cloud_cost(value, period_end, evidence_id):
            return {
                "kind": "cloud_cost",
                "value": value,
                "unit": "currency",
                "currency": "USD",
                "basis": "year_over_year",
                "period_end": period_end,
                "period_type": "annual",
                "currency_basis": "reported",
                "accounting_basis": None,
                "status": "validated",
                "evidence_ids": [evidence_id],
            }

        manual = {"drivers": [cloud_cost(100e6, "2024-12-31", "C1"), cloud_cost(130e6, "2025-12-31", "C2")]}
        priced = build_business_driver_assessment(manual)
        servicing = self._row(priced, "ai_servicing_cost")
        self.assertEqual((servicing["status"], servicing["current_direction"]), ("evidence_based", "deteriorating"))
        self.assertIn("cloud_cost: 2 observation(s)", servicing["historical_evidence"])
        self.assertEqual(servicing["evidence_ids"], ["C1", "C2"])

    def test_assessment_is_deterministic_and_accepts_operating_history_series(self):
        texts = [
            "Ending paid subscribers were 40 million as of December 31, 2024.",
            "Ending paid subscribers were 44 million as of December 31, 2025.",
        ]
        first = self._assess(texts)
        second = self._assess(list(reversed(texts)))
        self.assertEqual(first, second)
        self.assertEqual(first, build_business_driver_assessment(_extract_snippets(texts)))

        history = {
            "series": [
                {
                    "canonical_metric": "subscribers",
                    "observations": [
                        {"value": 40e6, "period_end": "2024-12-31", "evidence_id": "H1"},
                        {"value": 44e6, "period_end": "2025-12-31", "evidence_id": "H2"},
                    ],
                }
            ]
        }
        from_history = build_business_driver_assessment({}, operating_history=history)
        customers = self._row(from_history, "customer_growth")
        self.assertEqual((customers["status"], customers["current_direction"]), ("evidence_based", "improving"))
        self.assertEqual(customers["evidence_ids"], ["H1", "H2"])


if __name__ == "__main__":
    unittest.main()
