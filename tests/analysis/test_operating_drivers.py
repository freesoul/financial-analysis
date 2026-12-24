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


if __name__ == "__main__":
    unittest.main()
