"""Tests for the private watchlist store (Milestone 7.6)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from invest.briefing.watchlist import (
    empty_watchlist,
    load_watchlist,
    normalise_entries,
    remove_entry,
    save_watchlist,
    upsert_entry,
    watchlist_tickers,
)


class WatchlistTests(unittest.TestCase):
    def test_missing_watchlist_is_empty_without_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = load_watchlist(Path(tmp) / "watchlist.json")
            self.assertEqual(payload["entries"], [])
            self.assertFalse(payload["exists"])
            self.assertEqual(payload["warnings"], [])

    def test_upsert_normalizes_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "watchlist.json"
            upsert_entry({"ticker": " asml ", "name": "ASML Holding", "notes": "EUV"}, path)
            upsert_entry("ASML", path)
            upsert_entry("nvda", path)
            self.assertEqual(watchlist_tickers(path), ["ASML", "NVDA"])
            payload = load_watchlist(path)
            self.assertEqual(payload["entries"][0]["name"], "ASML Holding")
            self.assertEqual(payload["entries"][0]["notes"], "EUV")
            self.assertIsNotNone(payload["entries"][0]["added_at"])

    def test_remove_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "watchlist.json"
            save_watchlist([{"ticker": "ASML"}, {"ticker": "NVDA"}], path)
            remove_entry("asml", path)
            remove_entry("MISSING", path)
            self.assertEqual(watchlist_tickers(path), ["NVDA"])

    def test_corrupt_watchlist_recovers_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "watchlist.json"
            path.write_text("{not-json", encoding="utf-8")
            payload = load_watchlist(path)
            self.assertEqual(payload["entries"], [])
            self.assertTrue(payload["exists"])
            self.assertTrue(payload["warnings"])

    def test_watchlist_contains_no_portfolio_amounts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "watchlist.json"
            payload = upsert_entry({"ticker": "ASML", "value": 100000, "quantity": 10}, path)
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("value", stored["entries"][0])
            self.assertNotIn("quantity", stored["entries"][0])
            self.assertEqual(payload["schema"], "m7_6_watchlist_v1")

    def test_normalise_mixed_entries(self) -> None:
        entries, warnings = normalise_entries(["ko", {"symbol": "K.O."}, {"ticker": ""}, 42])
        self.assertEqual([row["ticker"] for row in entries], ["KO", "K.O."])
        self.assertEqual(len(warnings), 2)
        self.assertEqual(empty_watchlist()["entries"], [])


if __name__ == "__main__":
    unittest.main()
