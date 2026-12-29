"""Automatic portfolio news/event refresh and CLI opt-out tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from invest.analysis.news_events import refresh_portfolio_news_events
from invest.cli import build_parser


def _news_item() -> dict:
    return {
        "source_id": "sec_edgar",
        "title": "Acme Corp 8-K: announces semiconductor export compliance review",
        "summary": "Acme announced a review of export compliance for advanced chips sold to restricted destinations.",
        "text": "Acme announced a review of export compliance for advanced chips sold to restricted destinations.",
        "url": "https://www.sec.gov/Archives/edgar/data/1/0001/8-k.htm",
        "document_id": "0001-26-000001",
        "published_at": "2026-12-01T10:00:00Z",
        "discovered_at": "2026-12-01T10:05:00Z",
        "accessible": True,
        "publisher": "SEC EDGAR",
        "entities": ["ACME"],
        "jurisdiction": ["US"],
        "products": ["advanced chips"],
        "event_category": "export_control",
    }


def _issuer() -> dict:
    return {
        "issuer_id": "US:ACME",
        "ticker": "ACME",
        "symbol": "ACME",
        "name": "Acme Corp",
        "canonical_ticker": "ACME",
        "canonical_cik": "1",
        "research_eligible": True,
        "fund_like": False,
    }


class PortfolioNewsEventsAutoTests(unittest.TestCase):
    def test_cli_defaults_enable_automatic_news_and_events_with_opt_out_flags(self):
        parser = build_parser()
        defaults = parser.parse_args(["portfolio", "analyze", "--latest"])
        self.assertTrue(defaults.portfolio_news)
        self.assertTrue(defaults.portfolio_events)
        disabled = parser.parse_args(["portfolio", "analyze", "--latest", "--no-news", "--no-events"])
        self.assertFalse(disabled.portfolio_news)
        self.assertFalse(disabled.portfolio_events)
        only_events = parser.parse_args(["portfolio", "analyze", "--latest", "--no-news"])
        self.assertFalse(only_events.portfolio_news)
        self.assertTrue(only_events.portfolio_events)

    def test_offline_portfolio_refresh_reuses_cached_acquisition_without_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "events"
            cache.mkdir(parents=True)
            acquisition = {
                "schema": "m7_5_4b_news_acquisition_command_v1",
                "mode": "ACQUIRE_LIVE",
                "ticker": "ACME",
                "as_of": "2026-12-25",
                "source_acquisition": {
                    "schema": "m7_5_4b_source_acquisition_v1",
                    "as_of": "2026-12-25",
                    "requests": 1,
                    "results": [{"source_id": "sec_edgar", "status": "operational", "items": [_news_item()]}],
                    "items": [_news_item()],
                    "summary": {"providers_attempted": 1, "unique_items": 1},
                },
            }
            (cache / "acme_news_acquisition.json").write_text(json.dumps(acquisition), encoding="utf-8")
            before = {path.name for path in cache.iterdir()}
            summary = refresh_portfolio_news_events(
                [_issuer(), {"issuer_id": "CASH", "ticker": "CASH", "research_eligible": False, "fund_like": False}],
                as_of="2026-12-25",
                offline=True,
                depth="standard",
                event_cache_dir=cache,
                include_news=True,
                include_events=True,
            )
            self.assertEqual(summary["mode"], "cache_only")
            self.assertEqual(summary["processed"], 1)
            self.assertEqual(summary["news_processed"], 1)
            self.assertEqual(summary["events_processed"], 1)
            row = summary["tickers"][0]
            self.assertEqual(row["ticker"], "ACME")
            self.assertEqual(row["news"]["item_count"], 1)
            self.assertGreaterEqual(row["events"]["event_count"], 1)
            self.assertEqual(summary["errors"], [])
            self.assertEqual({path.name for path in cache.iterdir()}, before)

    def test_online_portfolio_refresh_acquires_once_and_persists_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "events"
            cache.mkdir(parents=True)
            bundle = {
                "as_of": "2026-12-30",
                "source_acquisition": {
                    "schema": "m7_5_4b_source_acquisition_v1",
                    "as_of": "2026-12-30",
                    "requests": 1,
                    "results": [{"source_id": "sec_edgar", "status": "operational", "items": [_news_item()]}],
                    "items": [_news_item()],
                    "summary": {"providers_attempted": 1, "unique_items": 1},
                },
                "documents": [_news_item()],
            }
            with (
                mock.patch("invest.analysis.news_events._event_http_client", return_value=object()),
                mock.patch("invest.analysis.news_events.acquire_live_event_bundle", return_value=bundle) as acquire,
            ):
                summary = refresh_portfolio_news_events(
                    [_issuer()],
                    as_of="2026-12-30",
                    offline=False,
                    depth="standard",
                    event_cache_dir=cache,
                    include_news=True,
                    include_events=True,
                )
            self.assertEqual(summary["mode"], "live")
            self.assertEqual(acquire.call_count, 1)
            self.assertEqual(summary["processed"], 1)
            self.assertTrue((cache / "acme_events.json").exists())
            self.assertTrue((cache / "events.json").exists())
            persisted = json.loads((cache / "acme_events.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(persisted["event_count"], 1)
            cached = refresh_portfolio_news_events(
                [_issuer()],
                as_of="2026-12-30",
                offline=True,
                depth="standard",
                event_cache_dir=cache,
                include_news=False,
                include_events=True,
            )
            self.assertEqual(cached["events_processed"], 1)
            self.assertGreaterEqual(cached["tickers"][0]["events"]["event_count"], 1)

    def test_cli_portfolio_analyze_calls_automatic_refresh_and_honors_no_news(self):
        from invest import cli

        with tempfile.TemporaryDirectory() as tmp:
            summary = {"schema": "portfolio_news_events_refresh_v1", "mode": "cache_only"}
            for extra, expect_news in (([], True), (["--no-news"], False)):
                report = {"integrated": {}}
                args = build_parser().parse_args(["portfolio", "analyze", "--latest", "--offline", "--format", "text", "--out-dir", tmp, *extra])
                with (
                    mock.patch("invest.cli._portfolio_inputs", return_value=({"as_of": "2026-12-25"}, {"as_of": "2026-12-25"})),
                    mock.patch("invest.cli.economic_factor_exposure_analysis", return_value=None),
                    mock.patch("invest.redflags.portfolio_service.resolve_positions", return_value=[_issuer()]),
                    mock.patch("invest.analysis.news_events.refresh_portfolio_news_events", return_value=summary) as refresh,
                    mock.patch("invest.portfolio.integrated.build_integrated_analysis", return_value=report),
                    mock.patch("invest.portfolio.integrated.write_integrated_reports", return_value={}),
                    redirect_stdout(StringIO()),
                ):
                    cli._handle_portfolio_analyze(args)
                self.assertEqual(refresh.call_count, 1)
                kwargs = refresh.call_args.kwargs
                self.assertEqual(kwargs["include_news"], expect_news)
                self.assertTrue(kwargs["include_events"])
                self.assertTrue(kwargs["offline"])
                self.assertEqual(report["integrated"]["news_events_refresh"], summary)


if __name__ == "__main__":
    unittest.main()
