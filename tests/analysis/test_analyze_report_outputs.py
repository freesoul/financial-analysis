"""`invest analyze` persisted report outputs and file-link stdout tests (offline)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from invest import cli


class _Args:
    def __init__(self, **overrides):
        self.ticker = ["ADBE"]
        self.exchange = None
        self.as_of = None
        self.reporting_currency = None
        self.research_depth = "standard"
        self.budget_eur = 1.0
        self.refresh = False
        self.refresh_tickers = None
        self.cache_dir = None
        self.output = None
        self.report = None
        self.html = None
        self.report_dir = None
        self.analyze_format = "text"
        self.stability_runs = 0
        self.stability_tickers = None
        self.stability_budget = 0.75
        self.estimate_only = False
        self.no_ai_cache = False
        self.max_ai_calls = None
        self.offline = False
        self.__dict__.update(overrides)


def _result(ticker: str) -> dict:
    return {
        "ticker": ticker,
        "as_of": "2026-12-27T00:00:00Z",
        "analysis_status": {"status": "complete", "label": "Complete", "reason": "bounded valuation published"},
        "market_data": {"quote_state": "ok", "fallback_used": False, "provider": "test", "price": 100.0, "currency": "USD"},
        "market": {"price": 100.0, "price_currency": "USD"},
        "identity": {"name": f"{ticker} Inc."},
        "valuation": {"base_upside_downside_pct": 10.0},
        "base_value_per_share_published": 110.0,
        "confidence": "medium",
        "claims": {},
        "eligibility": {},
        "valuation_model": {},
        "dependencies": {},
        "peers": {},
        "cost_of_capital": {},
        "ai_stability": {"runs": []},
    }


class AnalyzeReportOutputTests(unittest.TestCase):
    def _run(self, args, *, side_effect=None, markdown="# Analysis run status\n\nFull report body should not be printed.\n"):
        analyzed = side_effect if side_effect is not None else [_result(ticker) for ticker in args.ticker]
        with (
            mock.patch("invest.cli.analyze_ticker", side_effect=analyzed),
            mock.patch("invest.cli.render_analysis_markdown", return_value=markdown),
            mock.patch("invest.cli.sec_user_agent", return_value="Test Research test@example.com"),
            redirect_stdout(StringIO()) as out,
            redirect_stderr(StringIO()) as err,
        ):
            code = cli._handle_analyze(args)
        return code, out.getvalue(), err.getvalue()

    def test_default_writes_markdown_html_json_and_prints_file_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "reports"
            args = _Args(report_dir=str(report_dir), cache_dir=str(Path(tmp) / "cache"))
            code, out, _err = self._run(args)
            self.assertEqual(code, 0)
            markdown_path = report_dir / "adbe.md"
            html_path = report_dir / "adbe.html"
            json_path = report_dir / "adbe.json"
            for path in (markdown_path, html_path, json_path):
                self.assertTrue(path.is_file(), path)
            self.assertIn("# Analysis run status", markdown_path.read_text(encoding="utf-8"))
            html_text = html_path.read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", html_text)
            self.assertIn("<title>Investment research report — ADBE</title>", html_text)
            self.assertIn("ADBE Inc.", html_text)
            self.assertIn("100.00 USD", html_text)
            self.assertIn("110.00 USD", html_text)
            self.assertIn('id="overview"', html_text)
            self.assertNotIn("Full report body should not be printed.", html_text)
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["tickers"], ["ADBE"])
            self.assertEqual(payload["results"][0]["ticker"], "ADBE")
            for path in (markdown_path, html_path, json_path):
                self.assertIn(cli._report_path_uri(path), out)
            self.assertIn("Report files generated:", out)
            self.assertNotIn("Full report body should not be printed.", out)

    def test_explicit_paths_override_default_destinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = _Args(
                report=str(root / "custom" / "report.md"),
                html=str(root / "custom" / "report.html"),
                output=str(root / "custom" / "report.json"),
                report_dir=str(root / "unused-defaults"),
                cache_dir=str(root / "cache"),
            )
            code, out, _err = self._run(args)
            self.assertEqual(code, 0)
            expected = [root / "custom" / "report.md", root / "custom" / "report.html", root / "custom" / "report.json"]
            for path in expected:
                self.assertTrue(path.is_file(), path)
                self.assertIn(cli._report_path_uri(path), out)
            self.assertFalse((root / "unused-defaults").exists())

    def test_report_path_derives_sibling_html_when_html_not_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = _Args(
                report=str(root / "ADBE.md"),
                report_dir=str(root / "defaults"),
                cache_dir=str(root / "cache"),
            )
            code, out, _err = self._run(args)
            self.assertEqual(code, 0)
            self.assertTrue((root / "ADBE.md").is_file())
            self.assertTrue((root / "ADBE.html").is_file())
            self.assertTrue((root / "defaults" / "adbe.json").is_file())
            self.assertIn(cli._report_path_uri(root / "ADBE.html"), out)
            self.assertNotIn(cli._report_path_uri(root / "defaults" / "adbe.html"), out)

    def test_multiple_tickers_use_combined_default_basename(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "reports"
            args = _Args(ticker=["ADBE", "MSFT"], report_dir=str(report_dir), cache_dir=str(Path(tmp) / "cache"))
            code, out, _err = self._run(args)
            self.assertEqual(code, 0)
            for suffix in ("md", "html", "json"):
                path = report_dir / f"adbe_msft.{suffix}"
                self.assertTrue(path.is_file(), path)
                self.assertIn(cli._report_path_uri(path), out)

    def test_format_json_keeps_machine_stdout_contract_and_still_writes_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "reports"
            args = _Args(report_dir=str(report_dir), cache_dir=str(Path(tmp) / "cache"), analyze_format="json")
            code, out, _err = self._run(args)
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertEqual(payload["tickers"], ["ADBE"])
            self.assertNotIn("Report files generated:", out)
            for suffix in ("md", "html", "json"):
                self.assertTrue((report_dir / f"adbe.{suffix}").is_file())

    def test_failure_still_writes_reports_and_reports_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "reports"
            args = _Args(report_dir=str(report_dir), cache_dir=str(Path(tmp) / "cache"))
            code, out, _err = self._run(args, side_effect=[ValueError("simulated failure")])
            self.assertEqual(code, 2)
            self.assertIn("simulated failure", out)
            self.assertTrue((report_dir / "adbe.md").is_file())
            payload = json.loads((report_dir / "adbe.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["errors"][0]["ticker"], "ADBE")

    def test_json_and_markdown_persist_when_html_rendering_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "reports"
            args = _Args(report_dir=str(report_dir), cache_dir=str(Path(tmp) / "cache"))
            report = {"tickers": ["ADBE"], "results": [_result("ADBE")], "errors": []}
            with mock.patch("invest.cli.render_analysis_html", side_effect=RuntimeError("render failed")):
                with self.assertRaises(RuntimeError):
                    cli._write_analyze_reports(args, ["ADBE"], report, "# Report body\n", [])
            payload = json.loads((report_dir / "adbe.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["results"][0]["ticker"], "ADBE")
            self.assertTrue((report_dir / "adbe.md").is_file())
            self.assertFalse((report_dir / "adbe.html").exists())

    def test_invalid_html_destination_does_not_block_authoritative_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blocked_parent = root / "blocked"
            blocked_parent.write_text("not a directory", encoding="utf-8")
            args = _Args(
                report=str(root / "out" / "report.md"),
                html=str(blocked_parent / "report.html"),
                output=str(root / "out" / "report.json"),
                cache_dir=str(root / "cache"),
                report_dir=str(root / "defaults"),
            )
            report = {"tickers": ["ADBE"], "results": [_result("ADBE")], "errors": []}
            with mock.patch("invest.cli.render_markdown_html", return_value="<!DOCTYPE html><html></html>"):
                with self.assertRaises(OSError):
                    cli._write_analyze_reports(args, ["ADBE"], report, "# Report body\n", [])
            self.assertTrue((root / "out" / "report.json").is_file())
            self.assertTrue((root / "out" / "report.md").is_file())

    def test_report_uri_uses_wsl_localhost_uri_under_wsl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.html"
            path.write_text("<!DOCTYPE html>", encoding="utf-8")
            with mock.patch.dict(os.environ, {"WSL_DISTRO_NAME": "Ubuntu"}, clear=False):
                uri = cli._report_path_uri(path)
            expected = "file://wsl.localhost/Ubuntu/" + path.resolve().as_posix().lstrip("/")
            self.assertEqual(uri, expected)
            self.assertTrue(uri.startswith("file://wsl.localhost/Ubuntu/"))

    def test_open_in_browser_uses_windows_interop_under_wsl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.html"
            path.write_text("<!DOCTYPE html>", encoding="utf-8")
            with (
                mock.patch.dict(os.environ, {"WSL_DISTRO_NAME": "Ubuntu"}, clear=False),
                mock.patch("invest.cli._windows_cmd_executable", return_value="cmd.exe"),
                mock.patch("invest.cli.subprocess.Popen") as popen,
            ):
                self.assertTrue(cli._open_in_browser(path))
            command = popen.call_args.args[0]
            self.assertEqual(command[:4], ["cmd.exe", "/c", "start", ""])
            self.assertTrue(command[4].startswith("\\\\wsl.localhost\\Ubuntu\\"))

    def test_colliding_report_output_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            same = root / "report.json"
            args = _Args(report=str(same), html=str(root / "report.html"), output=str(same), cache_dir=str(root / "cache"))
            report = {"tickers": ["ADBE"], "results": [_result("ADBE")], "errors": []}
            with self.assertRaises(ValueError):
                cli._write_analyze_reports(args, ["ADBE"], report, "# Report body\n", [])
            self.assertFalse(same.exists())


if __name__ == "__main__":
    unittest.main()
