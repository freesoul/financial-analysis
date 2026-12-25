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

    def test_units_times_price_reconciles_and_forecasts(self):
        segment_financials = _segments({"name": "Devices", "revenue": 250.0, "currency": "USD"}, consolidated=250.0)
        evidence = [
            _ev(
                "U1",
                "The Devices segment shipped 2.0 million units and realized an average selling price of $125.00 per unit for the year ended December 31, 2025.",
            )
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        pair = extracted["pairs"][0]

        self.assertTrue(pair["reconciled"])
        self.assertEqual(pair["volume_kind"], "units")
        self.assertEqual(pair["price_kind"], "price")
        self.assertAlmostEqual(pair["computed_revenue"], 250.0e6)
        self.assertEqual(pair["currency"], "USD")

        forecast = _forecast(
            extracted,
            forward_guidance={
                "units": {"status": "validated", "source": "capacity plan", "values": [2.2e6, 2.4e6]},
                "price": {"status": "validated", "source": "pricing plan", "values": [130.0, 135.0], "currency": "USD"},
            },
            revenue=250.0,
        )
        self.assertTrue(forecast["available"])
        self.assertEqual(
            forecast["revenue_growth"],
            [round(2.2e6 * 130.0 / 250.0e6 - 1.0, 10), round(2.4e6 * 135.0 / (2.2e6 * 130.0) - 1.0, 10)],
        )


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

    def test_missing_period_becomes_qualitative_not_quantitative(self):
        segment_financials = _streaming_segment()
        evidence = [_ev("P1", "Average revenue per user was $12.50 in the Streaming segment.")]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        driver = extracted["drivers"][0]

        self.assertEqual(driver["status"], "qualitative")
        self.assertEqual(driver["period_end"], "2026-12-31")
        self.assertEqual(driver["value"], 12.5)
        self.assertTrue(any("period" in limitation for limitation in driver["limitations"]))
        self.assertFalse(any(pair["reconciled"] for pair in extracted["pairs"]))

    def test_future_dated_driver_is_qualitative(self):
        evidence = [_ev("F1", "The Streaming segment reported ending paid subscribers of 10.0 million as of December 31, 2027.")]
        extracted = _subscriber_extract(evidence, as_of="2026-12-31")
        driver = extracted["drivers"][0]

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

    def test_currency_mismatch_refuses_pair(self):
        segment_financials = _streaming_segment()
        evidence = [
            _ev("S1", "The Streaming segment reported ending paid subscribers of 42.0 million as of December 31, 2025."),
            _ev("S2", "Average revenue per user was EUR 12.50 for the year ended December 31, 2025 in the Streaming segment."),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials=segment_financials, evidence=evidence, as_of="2026-12-31")
        pair = extracted["pairs"][0]

        self.assertFalse(pair["reconciled"])
        self.assertEqual(pair["status"], "refused")
        self.assertEqual(pair["reason"], "currency_mismatch")
        self.assertFalse(any(item["status"] == "validated" for item in extracted["pairs"] if item["reconciled"]))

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

    def test_horizon_mismatch_is_refused_without_editing(self):
        assumptions = self._assumptions()
        original = copy.deepcopy(assumptions)
        forecast = {"available": True, "revenue_growth": [0.1, 0.1, 0.1], "pair_id": "p", "pair_ids": ["p"], "evidence_ids": ["E"]}
        rows, meta = apply_driver_forecast(assumptions=assumptions, driver_forecast=forecast)

        self.assertFalse(meta["applied"])
        self.assertTrue(meta["refused"])
        self.assertTrue(any("horizon_mismatch" in reason for reason in meta["reasons"]))
        self.assertEqual(rows, original)

    def test_missing_revenue_row_is_refused_not_added(self):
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

    def test_historical_values_alone_do_not_justify_a_forward_path(self):
        extracted = _subscriber_extract()
        forecast = _forecast(extracted, forward_guidance=None)

        self.assertFalse(forecast["available"])
        self.assertEqual(forecast["revenue_growth"], [])
        self.assertEqual(forecast["refusals"][0]["reason"], "missing_forward_path")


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

    def test_commodity_production_and_realized_price_are_volume_and_price_drivers(self):
        evidence = [
            _ev(
                "P1",
                "For the year ended December 31, 2025, production of 3.1 million barrels per day and a realized crude price of $72 per barrel.",
            )
        ]
        extracted = _non_pair_extract(evidence, as_of="2026-12-31")
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}

        self.assertEqual(by_kind["volume"]["status"], "validated")
        self.assertAlmostEqual(by_kind["volume"]["value"], 3.1e6)
        self.assertEqual(by_kind["volume"]["unit"], "barrels/day")
        self.assertEqual(by_kind["price"]["status"], "validated")
        self.assertAlmostEqual(by_kind["price"]["value"], 72.0)
        self.assertEqual(by_kind["price"]["unit"], "currency/barrel")
        self.assertEqual(by_kind["price"]["currency"], "USD")
        self.assertFalse(any(pair["reconciled"] for pair in extracted["pairs"]))

    def test_bank_nim_and_loan_growth_are_captured(self):
        evidence = [
            _ev(
                "B1",
                "For the year ended December 31, 2025, net interest margin of 3.1% and loans grew 4% year over year.",
            )
        ]
        extracted = _non_pair_extract(evidence, as_of="2026-12-31")
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}

        self.assertEqual(by_kind["nim"]["status"], "validated")
        self.assertAlmostEqual(by_kind["nim"]["value"], 0.031)
        self.assertEqual(by_kind["loan_growth"]["status"], "validated")
        self.assertAlmostEqual(by_kind["loan_growth"]["value"], 0.04)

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

    def test_missing_period_kpi_is_partial_instead_of_validated(self):
        evidence = [_ev("Q1", "ARR was $1.2 billion and operating margin of 24%.")]
        extracted = _non_pair_extract(evidence, as_of="2026-12-31")
        by_kind = {driver["kind"]: driver for driver in extracted["drivers"]}

        self.assertEqual(by_kind["arr"]["status"], "partial")
        self.assertAlmostEqual(by_kind["arr"]["value"], 1.2e9)
        self.assertEqual(by_kind["operating_margin"]["status"], "partial")
        self.assertTrue(extracted["available"])


class NonPairMetamorphicTests(unittest.TestCase):
    def test_billion_and_million_revenue_forms_are_economically_equal(self):
        def run(scale_text: str) -> dict:
            evidence = [_ev("R1", f"Q4 2026 revenue of ${scale_text}, up 12% year over year, with an operating margin of 24%.")]
            return _non_pair_extract(evidence)

        extracted_a = run("1.2 billion")
        extracted_b = run("1200 million")

        revenue_a = next(driver for driver in extracted_a["drivers"] if driver["kind"] == "revenue")
        revenue_b = next(driver for driver in extracted_b["drivers"] if driver["kind"] == "revenue")
        self.assertEqual(revenue_a["normalized_value"], revenue_b["normalized_value"])
        self.assertEqual(revenue_a["normalized_value"], 1200.0)
        self.assertEqual(revenue_a["normalized_unit"], "millions")
        self.assertEqual(revenue_b["normalized_unit"], "millions")
        self.assertEqual(revenue_a["category"], "financial_observation")
        self.assertEqual(revenue_a["period_type"], revenue_b["period_type"])
        self.assertEqual(extracted_a["driver_count"], extracted_b["driver_count"])
        self.assertEqual(extracted_a["counts"], extracted_b["counts"])
        self.assertEqual(extracted_a["discovered_kinds"], extracted_b["discovered_kinds"])
        self.assertEqual(revenue_a["value"], 1.2e9)

    def test_evidence_order_does_not_change_non_pair_extraction(self):
        evidence = [
            _ev("R1", "Q4 2026 revenue of $13.4 billion."),
            _ev("R2", "Revenue grew 12% year over year in Q4 2026."),
            _ev("R3", "FX-neutral growth was 11% on a foreign exchange neutral basis in Q4 2026."),
        ]
        extracted_a = _non_pair_extract(evidence)
        extracted_b = _non_pair_extract(list(reversed(evidence)))

        self.assertEqual(extracted_a["drivers"], extracted_b["drivers"])
        self.assertEqual(extracted_a["pairs"], extracted_b["pairs"])
        self.assertEqual(extracted_a["driver_count"], extracted_b["driver_count"])
        self.assertEqual(extracted_a["discovered_kinds"], extracted_b["discovered_kinds"])
        self.assertEqual(extracted_a["refusals"], extracted_b["refusals"])
        fx = next(driver for driver in extracted_a["drivers"] if driver["kind"] == "fx")
        self.assertAlmostEqual(fx["value"], 0.01)
        self.assertEqual(sorted(fx["evidence_ids"]), ["R2", "R3"])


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

    def test_lone_company_fact_revenue_is_a_financial_observation_not_a_driver(self):
        evidence = [
            _ev(
                "F1",
                "NFLX revenue = 49,734.633 USD million (or million shares) from SEC companyfacts annual period 2025-12-31; basis reported/derived.",
                kind="sec_company_fact",
                metadata={"metric": "revenue", "period_end": "2025-12-31"},
            )
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials={}, evidence=evidence, as_of="2026-12-31")
        revenue = next(driver for driver in extracted["drivers"] if driver["kind"] == "revenue")
        counts = extracted["counts"]

        self.assertEqual(revenue["category"], "financial_observation")
        self.assertEqual(revenue["status"], "validated")
        self.assertAlmostEqual(revenue["normalized_value"], 49734.633)
        self.assertEqual(counts["financial_observations"], 1)
        self.assertEqual(counts["operating_kpis"], 0)
        self.assertEqual(counts["drivers"], 0)
        self.assertEqual(counts["economic_drivers"], 0)
        self.assertEqual(counts["reconciled_identities"], 0)
        self.assertEqual(extracted["driver_count"], 0)
        self.assertFalse(extracted["available"])
        self.assertIn("no_numeric_operating_driver", [item["reason"] for item in extracted["refusals"]])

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

    def test_thousands_and_millions_forms_normalize_to_the_same_driver(self):
        evidence = [
            _ev("A1", "Q4 2026 revenue of $13,400 million."),
            _ev("A2", "Q4 2026 revenue of $13.4 billion."),
        ]
        extracted = extract_operating_drivers(classification={}, segment_financials={}, evidence=evidence, as_of="2027-03-31")
        revenues = [driver for driver in extracted["drivers"] if driver["kind"] == "revenue" and driver["status"] != "refused"]

        self.assertEqual(len(revenues), 1)
        self.assertEqual(revenues[0]["normalized_value"], 13400.0)
        self.assertEqual(revenues[0]["normalized_unit"], "millions")
        self.assertEqual(revenues[0]["value_scale"], 1e6)
        self.assertEqual(sorted(revenues[0]["evidence_ids"]), ["A1", "A2"])

    def test_rates_keep_fraction_normalization(self):
        evidence = [_ev("O1", "Occupancy was 85% for the year ended December 31, 2025.")]
        extracted = extract_operating_drivers(classification={}, segment_financials={}, evidence=evidence, as_of="2026-12-31")
        occupancy = next(driver for driver in extracted["drivers"] if driver["kind"] == "occupancy")

        self.assertAlmostEqual(occupancy["normalized_value"], 0.85)
        self.assertEqual(occupancy["normalized_unit"], "fraction")
        self.assertIsNone(occupancy["value_scale"])
        self.assertIsNone(occupancy["value_scale_source"])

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


if __name__ == "__main__":
    unittest.main()
