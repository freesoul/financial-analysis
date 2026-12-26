"""Milestone 7.5.6 WP11 tests: macro freshness, sector operating coverage and rotation gate."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta

from invest.conditions.production import (
    _PRODUCTION_FRED_SERIES,
    _frequency_from_dates,
    _freshness_status,
    build_live_fred_doc,
)
from invest.conditions.sectors import SECTOR_PROXIES, build_sector_conditions


class ProductionConditionsTests(unittest.TestCase):
    def test_live_fred_doc_requests_point_in_time_vintage_and_sector_series(self):
        calls = []

        class _Client:
            def __init__(self, http, api_key):
                self.api_key = api_key

            def observations(self, series_id, **kwargs):
                calls.append((series_id, kwargs))
                return {"observations": [{"date": "2026-11-01", "value": "1.0"}]}, None

        import invest.conditions.production as production

        original = production.FredClient
        production.FredClient = _Client
        try:
            doc = build_live_fred_doc(object(), datetime(2026, 12, 26, tzinfo=UTC), "key")
        finally:
            production.FredClient = original
        self.assertTrue(calls)
        requested = {series_id for series_id, _kwargs in calls}
        self.assertIn("IPG331S", requested)
        self.assertIn("CPIAUCSL", requested)
        for _series_id, kwargs in calls:
            self.assertEqual(kwargs.get("realtime_start"), kwargs.get("observation_start"))
            self.assertEqual(kwargs.get("realtime_end"), "2026-12-26")
        self.assertEqual(doc["provider_metadata"]["vintage_end"], "2026-12-26")
        self.assertEqual(doc["series"]["CPIAUCSL"]["frequency"], "unknown")

    def test_sector_operating_series_are_included_in_production_fetch(self):
        for required in ("IPG331S", "DRTSCILM", "IPG3344S", "HOUST", "IPG3254S", "IPG311S"):
            self.assertIn(required, _PRODUCTION_FRED_SERIES)
        self.assertIn("CPIAUCSL", _PRODUCTION_FRED_SERIES)

    def test_frequency_inference_and_frequency_aware_freshness(self):
        monthly = [(datetime(2025, 1, 1, tzinfo=UTC) + timedelta(days=30 * index)).date().isoformat() for index in range(12)]
        self.assertEqual(_frequency_from_dates(monthly), "monthly")
        as_of = datetime(2026, 12, 26, tzinfo=UTC)
        # Monthly first-of-month observation with normal publication lag is fresh, not stale.
        self.assertEqual(_freshness_status("2026-11-01", as_of, interval_days=30), "fresh")
        # A daily series at the same observation date is genuinely stale.
        self.assertEqual(_freshness_status("2026-11-01", as_of, interval_days=1), "stale")
        self.assertEqual(_freshness_status("2026-10-01", as_of, interval_days=30), "stale")
        self.assertEqual(_freshness_status("2026-07-01", as_of, interval_days=30), "very_stale")
        self.assertEqual(_freshness_status(None, as_of, interval_days=30), "unavailable")

    def test_sector_conditions_show_operating_cycle_and_refuse_rotation_without_valuation(self):
        as_of = datetime(2026, 12, 26, tzinfo=UTC)
        # Synthetic daily prices for SPY + Industrials sector proxy.
        start = datetime(2025, 12, 1, tzinfo=UTC)
        sessions = []
        price = 100.0
        for index in range(260):
            day = start + timedelta(days=index)
            if day.weekday() >= 5:
                continue
            price *= 1.0008 if index % 3 else 0.999
            sessions.append({"date": day.date().isoformat(), "adjusted_close": round(price, 4), "close": round(price, 4)})
        prices = {"SPY.US": sessions, "XLI.US": sessions}
        # Synthetic monthly operating series with >24 history points for level/momentum percentiles.
        monthly_dates = []
        monthly_values = []
        for index in range(72):
            year = 2020 + index // 12
            month = index % 12 + 1
            monthly_dates.append(f"{year}-{month:02d}-01")
            monthly_values.append(100.0 + index * 0.8)
        fred_doc = {
            "provider_metadata": {"vintage_end": "2026-12-26"},
            "series": {
                "DEXUSEU": {"dates": monthly_dates, "values": [1.1] * len(monthly_dates), "frequency": "monthly"},
                "INDPRO": {"dates": monthly_dates, "values": monthly_values, "frequency": "monthly"},
                "AMTMNO": {"dates": monthly_dates, "values": monthly_values, "frequency": "monthly"},
            },
        }
        sector_fixture = {"prices": prices}
        result = build_sector_conditions(sector_fixture, fred_doc, {}, {}, as_of)
        by_ticker = {row["proxy_etf"]: row for row in result["sectors"]}
        xli = by_ticker["XLI"]
        self.assertNotEqual(xli.get("status"), "missing_price")
        self.assertGreaterEqual(xli["operating_cycle_view"]["indicator_count"], 2)
        self.assertNotEqual(xli["operating_cycle_view"]["classification"], "insufficient_evidence")
        self.assertIn("operating_cycle_evidence", xli["rotation_readiness"]["present_evidence"])
        self.assertIn("sector_valuation_cycle_evidence", xli["rotation_readiness"]["missing_evidence"])
        self.assertFalse(xli["rotation_readiness"]["sector_rotation_ready"])
        self.assertEqual(result["sector_rotation_conclusion"]["status"], "not_supported_missing_valuation_cycle_evidence")
        self.assertEqual(result["sector_rotation_conclusion"]["ready_sector_count"], 0)
        self.assertEqual(xli["valuation_view"]["status"], "insufficient_evidence")
        self.assertIn("sector_fundamental_valuation_history", xli["valuation_view"]["missing_evidence"])
        self.assertEqual(len(SECTOR_PROXIES), 11)


if __name__ == "__main__":
    unittest.main()
