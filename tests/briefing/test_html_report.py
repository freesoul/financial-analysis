"""Standalone interactive HTML briefing renderer tests (offline)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from invest.briefing.html_report import render_briefing_html
from invest.briefing.render import public_report
from invest.briefing.report_view import _write_outputs
from tests.briefing.test_render import PRIVATE_MARKERS, quiet_report, rich_report


class BriefingHtmlTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = rich_report()
        self.html = render_briefing_html(self.report)

    def test_standalone_offline_document_without_external_assets(self) -> None:
        self.assertTrue(self.html.startswith("<!DOCTYPE html>"))
        self.assertIn("<style>", self.html)
        self.assertIn("<script>", self.html)
        self.assertNotIn("<link", self.html)
        self.assertNotIn("cdn.", self.html)
        self.assertNotIn("src=\"http", self.html)
        self.assertIn('id="briefing-search"', self.html)
        self.assertIn('data-filterable="development"', self.html)
        self.assertIn('class="sortable"', self.html)
        self.assertIn("data-details-action", self.html)

    def test_structured_sections_and_content_are_present(self) -> None:
        for section_id in (
            "overview",
            "attention",
            "portfolio",
            "opportunities",
            "risks",
            "upcoming",
            "research",
            "decisions",
            "macro",
            "sectors",
            "theses",
            "valuation",
            "sources",
            "freshness",
            "metrics",
        ):
            self.assertIn(f'id="{section_id}"', self.html)
        self.assertIn("EU export-control ruling restricts DUV servicing in China", self.html)
        self.assertIn("ASML Holding", self.html)
        self.assertIn("What share of revenue is China DUV servicing?", self.html)
        self.assertIn("Actionable (1)", self.html)
        self.assertIn("Conditional (1)", self.html)
        self.assertIn("Withheld (1)", self.html)
        self.assertIn("Semiconductor export shock", self.html)
        self.assertIn("Top holdings", self.html)

    def test_default_view_is_public_sanitized(self) -> None:
        for marker in PRIVATE_MARKERS:
            self.assertNotIn(marker, self.html)
        self.assertIn("Public-sanitized rendering", self.html)
        self.assertIn("MSFT", self.html)
        self.assertIn("30.0%", self.html)
        private_html = render_briefing_html(self.report, include_private=True)
        self.assertIn("200,000.00", private_html)
        self.assertIn("Private local report", private_html)

    def test_untrusted_text_and_urls_are_escaped(self) -> None:
        report = rich_report()
        report["developments"][0]["title"] = '<script>alert("xss")</script>'
        report["developments"][0]["source"]["url"] = "javascript:alert(1)"
        report["developments"][0]["source"]["title"] = "<img src=x onerror=alert(1)>"
        rendered = render_briefing_html(report)
        self.assertNotIn('<script>alert("xss")</script>', rendered)
        self.assertIn("&lt;script&gt;alert", rendered)
        self.assertNotIn('href="javascript:', rendered)
        self.assertNotIn("<a href=\"javascript:", rendered)
        self.assertNotIn("<img src=x", rendered)
        self.assertIn("&lt;img src=x", rendered)

    def test_safe_source_url_is_linked(self) -> None:
        report = rich_report()
        report["developments"][0]["source"]["url"] = "https://example.com/filing?a=1&b=2"
        rendered = render_briefing_html(report)
        self.assertIn('href="https://example.com/filing?a=1&amp;b=2"', rendered)
        self.assertIn('rel="noopener noreferrer"', rendered)

    def test_quiet_day_report_renders_explicit_empty_state(self) -> None:
        rendered = render_briefing_html(quiet_report())
        self.assertIn("Quiet day", rendered)
        self.assertIn("None justified by current evidence.", rendered)

    def test_public_report_and_html_agree_on_sanitization(self) -> None:
        public = public_report(self.report)
        self.assertEqual(public["privacy"]["public_sanitized"], True)
        rendered = render_briefing_html(public)
        self.assertFalse(any(marker in rendered for marker in PRIVATE_MARKERS))


class BriefingHtmlOutputTests(unittest.TestCase):
    def test_write_outputs_publishes_latest_and_dated_interactive_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            report = rich_report()
            paths = _write_outputs(report, out_dir=out_dir)
            latest = Path(paths["latest_executive_html"])
            dated = Path(paths["dated_executive_html"])
            self.assertTrue(latest.is_file())
            self.assertTrue(dated.is_file())
            self.assertEqual(latest.name, "latest_executive.html")
            self.assertTrue(dated.name.endswith(".executive.html"))
            content = latest.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", content)
            self.assertIn('id="briefing-search"', content)
            for marker in PRIVATE_MARKERS:
                self.assertNotIn(marker, content)

    def test_cli_announcement_prints_path_and_attempts_browser_open(self) -> None:
        from invest.cli import _announce_briefing_html

        with tempfile.TemporaryDirectory() as tmp:
            html_path = Path(tmp) / "latest_executive.html"
            html_path.write_text("<!DOCTYPE html>", encoding="utf-8")
            report = {"state": {"outputs": {"latest_executive_html": str(html_path)}}}
            stream = io.StringIO()
            stream.isatty = lambda: True  # type: ignore[method-assign]
            stderr = io.StringIO()
            with mock.patch("invest.cli.sys.stdout", stream), redirect_stderr(stderr), mock.patch("invest.cli._open_in_browser", return_value=True) as opened:
                resolved = _announce_briefing_html(report)
            self.assertEqual(resolved, html_path.resolve())
            self.assertIn("HTML briefing:", stderr.getvalue())
            self.assertIn(str(html_path.resolve()), stderr.getvalue())
            opened.assert_called_once_with(html_path.resolve())

    def test_cli_announcement_respects_no_open(self) -> None:
        from invest.cli import _announce_briefing_html

        with tempfile.TemporaryDirectory() as tmp:
            html_path = Path(tmp) / "latest_executive.html"
            html_path.write_text("<!DOCTYPE html>", encoding="utf-8")
            report = {"state": {"outputs": {"latest_executive_html": str(html_path)}}}
            stream = io.StringIO()
            stream.isatty = lambda: True  # type: ignore[method-assign]
            stderr = io.StringIO()
            with mock.patch("invest.cli.sys.stdout", stream), redirect_stderr(stderr), mock.patch("invest.cli._open_in_browser", return_value=True) as opened:
                _announce_briefing_html(report, open_browser=False)
            opened.assert_not_called()
            self.assertIn("HTML briefing:", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
