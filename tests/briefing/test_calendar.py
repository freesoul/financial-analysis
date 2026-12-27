"""Offline tests for briefing market calendar and session logic."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from invest.briefing.calendar import market_session, resolve_timezone, resolve_timezone_details, session_context


class TimezoneResolutionTests(unittest.TestCase):
    """Timezone resolution honours explicit values, environment and fallback."""

    def test_default_timezone(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_timezone(), "Europe/Luxembourg")

    def test_explicit_timezone_wins(self):
        self.assertEqual(resolve_timezone("America/New_York"), "America/New_York")

    def test_environment_timezone_honoured(self):
        with mock.patch.dict(os.environ, {"INVEST_TIMEZONE": "Europe/Berlin"}):
            self.assertEqual(resolve_timezone(), "Europe/Berlin")
            self.assertEqual(resolve_timezone_details()["source"], "environment")

    def test_invalid_timezone_falls_back_with_reason(self):
        details = resolve_timezone_details("Not/AZone")
        self.assertEqual(details["timezone"], "Europe/Luxembourg")
        self.assertTrue(details["fallback"])
        self.assertFalse(details["valid"])
        self.assertIn("Not/AZone", details["reason"])


class MarketSessionTests(unittest.TestCase):
    """Weekend, holiday, phase and DST behaviour of market_session."""

    def test_weekend_status(self):
        session = market_session("2026-01-03T10:00:00+01:00")  # Saturday
        self.assertTrue(session["is_weekend"])
        self.assertFalse(session["is_trading_day"])
        self.assertEqual(session["markets"]["us"]["status"], "weekend")
        self.assertEqual(session["markets"]["europe"]["status"], "weekend")
        self.assertIn("2026-01-05", session["next_open"])

    def test_christmas_holiday_all_markets(self):
        session = market_session("2026-12-25T10:00:00+01:00")  # Friday, Christmas
        self.assertEqual(session["holiday_name"], "Christmas Day")
        self.assertEqual(session["markets"]["us"]["status"], "holiday")
        self.assertEqual(session["markets"]["europe"]["status"], "holiday")
        self.assertEqual(session["markets"]["luxembourg"]["status"], "holiday")

    def test_us_observed_holiday_while_europe_trades(self):
        session = market_session("2026-07-03T10:00:00+02:00")  # US Independence Day observed
        self.assertEqual(session["markets"]["us"]["status"], "holiday")
        self.assertEqual(session["markets"]["us"]["holiday_name"], "Independence Day (observed)")
        self.assertEqual(session["markets"]["europe"]["status"], "regular_hours")

    def test_pre_market_phases(self):
        session = market_session("2026-01-05T08:30:00+01:00")  # Monday 08:30 Berlin
        self.assertEqual(session["markets"]["europe"]["status"], "pre_market")
        self.assertEqual(session["markets"]["us"]["status"], "closed")  # 02:30 ET, before pre-market
        afternoon = market_session("2026-01-05T14:00:00+01:00")  # 08:00 ET
        self.assertEqual(afternoon["markets"]["us"]["status"], "pre_market")
        self.assertEqual(afternoon["markets"]["europe"]["status"], "regular_hours")

    def test_regular_hours_both_markets(self):
        session = market_session("2026-01-05T16:00:00+01:00")  # 10:00 ET
        self.assertEqual(session["markets"]["europe"]["status"], "regular_hours")
        self.assertEqual(session["markets"]["us"]["status"], "regular_hours")
        self.assertTrue(session["is_trading_day"])

    def test_after_hours_and_closed_phases(self):
        evening_europe = market_session("2026-01-05T18:30:00+01:00")  # 12:30 ET
        self.assertEqual(evening_europe["markets"]["europe"]["status"], "after_hours")
        self.assertEqual(evening_europe["markets"]["us"]["status"], "regular_hours")
        late = market_session("2026-01-05T23:00:00+01:00")  # 17:00 ET
        self.assertEqual(late["markets"]["us"]["status"], "after_hours")
        self.assertEqual(late["markets"]["europe"]["status"], "closed")
        early = market_session("2026-01-05T06:00:00+01:00")
        self.assertEqual(early["markets"]["europe"]["status"], "closed")

    def test_dst_mismatch_week_offsets(self):
        # 2026-03-09: US on EDT (-04:00) since Mar 8, Europe still CET (+01:00).
        session = market_session("2026-03-09T15:30:00+01:00")
        self.assertIn("-04:00", session["markets"]["us"]["regular_open"])
        self.assertIn("+01:00", session["markets"]["europe"]["regular_open"])
        self.assertEqual(session["markets"]["us"]["status"], "regular_hours")  # 09:30 EDT open

    def test_dst_aligned_week_offsets(self):
        # 2026-03-30: both on summer time (6h transatlantic gap).
        session = market_session("2026-03-30T15:30:00+02:00")
        self.assertIn("-04:00", session["markets"]["us"]["regular_open"])
        self.assertIn("+02:00", session["markets"]["europe"]["regular_open"])
        self.assertEqual(session["markets"]["us"]["status"], "regular_hours")  # exactly 09:30 EDT

    def test_inferred_session_labels(self):
        self.assertEqual(market_session("2026-01-05T08:30:00+01:00")["session"], "morning")
        self.assertEqual(market_session("2026-01-05T14:00:00+01:00")["session"], "pre-us")
        self.assertEqual(market_session("2026-01-05T16:30:00+01:00")["session"], "intraday")
        self.assertEqual(market_session("2026-01-05T23:00:00+01:00")["session"], "close")

    def test_explicit_session_and_validation(self):
        session = market_session("2026-01-05T08:30:00+01:00", session="close")
        self.assertEqual(session["session"], "close")
        with self.assertRaises(ValueError):
            market_session("2026-01-05T08:30:00+01:00", session="lunch")

    def test_next_open_skips_weekend_and_holiday(self):
        # Friday 2026-12-25 is a holiday; next Europe open is Monday 2026-12-28.
        session = market_session("2026-12-25T10:00:00+01:00")
        self.assertIn("2026-12-28", session["markets"]["europe"]["next_open"])


class SessionContextTests(unittest.TestCase):
    """The orchestrator wrapper exposes the documented compact keys."""

    def test_context_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            context = session_context("2026-01-05T16:00:00+01:00")
        for key in ("local_time", "date", "timezone", "session", "markets", "label"):
            self.assertIn(key, context)
        self.assertEqual(context["date"], "2026-01-05")
        self.assertEqual(context["timezone"], "Europe/Luxembourg")
        self.assertEqual(context["label"], context["session"])


if __name__ == "__main__":
    unittest.main()
