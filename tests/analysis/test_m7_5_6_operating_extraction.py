"""Milestone 7.5.6 WP10 tests: operating revenue label canonicalization and resolved conflicts."""

from __future__ import annotations

import unittest
from datetime import date

from invest.analysis.independent_forecast import (
    _candidate_historical_revenue_trend,
    _definition_changed_for,
)
from invest.analysis.operating_history import _metric_for_label


def _series(definition: str, values: list[float]) -> dict:
    periods = ["2023-12-31", "2024-12-31", "2025-12-31"][: len(values)]
    return {
        "canonical_metric": "revenue",
        "period_kind": "annual",
        "unit": "m",
        "accounting_basis": "reported",
        "definition": definition,
        "periods": periods,
        "values": values,
        "observations": [{"period_end": period, "value": value, "available_at": f"{int(period[:4]) + 1}-02-20"} for period, value in zip(periods, values, strict=False)],
        "observation_count": len(values),
    }


class RevenueLabelTests(unittest.TestCase):
    def test_revenue_labels_canonicalize_selectively(self):
        for label in ("Net operating revenues", "Net Operating Revenues", "Total net revenues", "Operating revenues", "Net sales", "Revenues", "Total revenues"):
            metric, unit, _clean = _metric_for_label(label, None)
            self.assertEqual(metric, "revenue", label)
            self.assertEqual(unit, "currency", label)

        # Non-total revenue labels must not canonicalize to revenue.
        cases = {
            "Cost of revenues": "cost_of_revenue",
            "Deferred revenue": "deferred_revenue",
            "Subscription revenue": "subscription_revenue",
            "Rental revenue": "rental_revenue",
        }
        for label, expected in cases.items():
            metric, _unit, _clean = _metric_for_label(label, None)
            self.assertEqual(metric, expected, label)


class ConflictResolutionTests(unittest.TestCase):
    def test_resolved_superseded_conflict_keeps_surviving_series_comparable(self):
        survivor = _series("Net operating revenues", [45754.0, 47061.0, 47941.0])
        history = {
            "series": [
                survivor,
                _series("Net Operating Revenues", [45754.0, 47061.0, 47941.0]),
                {
                    "canonical_metric": "revenue",
                    "period_kind": "annual",
                    "unit": "m",
                    "definition": "Consolidated gross revenues",
                    "periods": ["2023-12-31", "2024-12-31", "2025-12-31"],
                    "values": [93862.0, 99043.0, 102800.0],
                    "observations": [
                        {"period_end": "2023-12-31", "value": 93862.0},
                        {"period_end": "2024-12-31", "value": 99043.0},
                        {"period_end": "2025-12-31", "value": 102800.0},
                    ],
                    "observation_count": 3,
                },
            ],
            "conflicts": [
                {
                    "canonical_metric": "revenue",
                    "period_end": "2025-12-31",
                    "existing_value": 102800.0,
                    "restated_value": 47941.0,
                    "resolution": "latest available publication used; earlier observation marked superseded",
                }
            ],
        }
        self.assertFalse(_definition_changed_for(history, "revenue", survivor))
        notes: list[str] = []
        candidate = _candidate_historical_revenue_trend(history, 5, date(2026, 12, 26), notes)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["forecast_classification"], "historical_revenue_trend")
        self.assertEqual(len(candidate["revenue_growth"]), 5)

    def test_superseded_old_value_series_remains_definition_changed(self):
        old_series = _series("Consolidated gross revenues", [93862.0, 99043.0, 102800.0])
        history = {
            "series": [old_series],
            "conflicts": [
                {
                    "canonical_metric": "revenue",
                    "period_end": "2025-12-31",
                    "existing_value": 102800.0,
                    "restated_value": 47941.0,
                    "resolution": "latest available publication used; earlier observation marked superseded",
                }
            ],
        }
        self.assertTrue(_definition_changed_for(history, "revenue", old_series))


if __name__ == "__main__":
    unittest.main()
