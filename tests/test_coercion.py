"""Focused tests for shared scalar, date and URL coercion helpers."""

from __future__ import annotations

import math
import unittest
from datetime import date, datetime

from invest.coercion import (
    as_text,
    as_text_or_empty,
    canonical_url,
    clamp,
    clamp01,
    float_or_default,
    linear_percentile,
    mean,
    median,
    optional_text,
    parse_date,
    require_date,
    safe_divide,
    strict_float,
    to_float,
)


class CoercionTests(unittest.TestCase):
    def test_to_float_handles_strings_bool_and_non_finite(self):
        self.assertEqual(to_float("2.5"), 2.5)
        self.assertIsNone(to_float(True))
        self.assertIsNone(to_float("nan"))
        self.assertIsNone(to_float("inf"))
        self.assertEqual(to_float(None, 0.0), 0.0)
        self.assertEqual(to_float("bad", 3.0), 3.0)

    def test_strict_float_rejects_strings_and_bools(self):
        self.assertEqual(strict_float(2), 2.0)
        self.assertIsNone(strict_float("2"))
        self.assertIsNone(strict_float(False))
        self.assertIsNone(strict_float(math.inf))

    def test_text_helpers(self):
        self.assertEqual(as_text(None), "")
        self.assertEqual(as_text("  hi "), "hi")
        self.assertEqual(as_text(0), "0")
        self.assertEqual(as_text_or_empty(None), "")
        self.assertEqual(as_text_or_empty(0), "")
        self.assertEqual(as_text_or_empty(" value "), "value")
        self.assertIsNone(optional_text("   "))
        self.assertEqual(optional_text(" value "), "value")

    def test_float_or_default_raises_on_malformed_values(self):
        self.assertEqual(float_or_default(None, 2.0), 2.0)
        self.assertEqual(float_or_default("3.5"), 3.5)
        with self.assertRaises(ValueError):
            float_or_default("bad")

    def test_date_helpers(self):
        self.assertEqual(parse_date("2026-03-31T10:00:00Z"), date(2026, 3, 31))
        self.assertEqual(parse_date(datetime(2026, 1, 2, 3, 4)), date(2026, 1, 2))
        self.assertIsNone(parse_date("not-a-date"))
        self.assertIsNone(parse_date(None))
        self.assertEqual(require_date("2026-03-31"), date(2026, 3, 31))
        with self.assertRaises(ValueError):
            require_date("2026-13-01")

    def test_clamp_and_safe_divide(self):
        self.assertEqual(clamp(5, 0, 3), 3)
        self.assertEqual(clamp01(1.5), 1.0)
        self.assertEqual(clamp01(-0.2), 0.0)
        self.assertEqual(safe_divide(1, 4), 0.25)
        self.assertIsNone(safe_divide(1, 0))
        self.assertEqual(safe_divide(1, 0, allow_zero_denominator=True), 0.0)
        self.assertIsNone(safe_divide(None, 2))
        self.assertIsNone(safe_divide(1, "bad"))
        self.assertIsNone(safe_divide(1e308, 1e-308))

    def test_mean_and_median_filter_non_numeric(self):
        self.assertIsNone(mean([None, "bad", float("nan")]))
        self.assertEqual(mean([1, "3", None, 5]), 3.0)
        self.assertEqual(median([3, 1, 2]), 2.0)
        self.assertEqual(median([1, 2, 3, 4]), 2.5)
        self.assertIsNone(median([]))

    def test_linear_percentile(self):
        self.assertIsNone(linear_percentile([], 0.5))
        self.assertEqual(linear_percentile([4.0], 0.5), 4.0)
        self.assertEqual(linear_percentile([0.0, 10.0], 0.25), 2.5)
        self.assertEqual(linear_percentile([0.0, 10.0], 0.5), 5.0)

    def test_canonical_url(self):
        self.assertIsNone(canonical_url(None))
        self.assertIsNone(canonical_url("not a url"))
        self.assertIsNone(canonical_url("/relative"))
        self.assertEqual(
            canonical_url("HTTPS://Example.COM/path/?b=2&utm_source=x&a=1"),
            "https://example.com/path?a=1&b=2",
        )


if __name__ == "__main__":
    unittest.main()
