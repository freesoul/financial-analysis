"""Milestone 7.4 WP14 — unified integrated analysis and rendering tests."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

from invest.cli import build_parser
from invest.portfolio.accounting import compute_portfolio
from invest.portfolio.integrated import (
    INTEGRATED_SCHEMA,
    REPORT_SECTIONS,
    build_integrated_analysis,
    export_integrated_report,
    render_integrated_html,
    render_integrated_markdown,
    write_integrated_reports,
)

ROOT = Path(__file__).resolve().parents[2]


def _portfolio():
    return json.loads((ROOT / "fixtures" / "synthetic" / "portfolio" / "synthetic_portfolio.json").read_text(encoding="utf-8"))


def _computed(portfolio):
    return compute_portfolio(portfolio, as_of=date(2026, 12, 25))


class IntegratedAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Load/compute the synthetic portfolio once and build the default offline
        # report once; variant tests deep-copy the inputs so builds stay isolated.
        cls._tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmp.cleanup)
        cls._portfolio = _portfolio()
        cls._computed = _computed(cls._portfolio)
        cls._default_report = build_integrated_analysis(
            copy.deepcopy(cls._portfolio),
            copy.deepcopy(cls._computed),
            analyses_dir=Path(cls._tmp.name) / "analyses",
            cache=Path(cls._tmp.name) / "cache",
            as_of="2026-12-25",
            offline=True,
            estimate_only=True,
        )

    def _build(self, tmp, **kwargs):
        kwargs.setdefault("analyses_dir", Path(tmp) / "analyses")
        kwargs.setdefault("cache", Path(tmp) / "cache")
        kwargs.setdefault("as_of", "2026-12-25")
        return build_integrated_analysis(copy.deepcopy(self._portfolio), copy.deepcopy(self._computed), **kwargs)

    def test_report_has_all_23_sections_and_agrees_across_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self._default_report
            self.assertEqual(report["schema_version"], INTEGRATED_SCHEMA)
            self.assertEqual(report["view"], "analyze")
            self.assertEqual(report["command"], "analyze")
            sections = report["integrated"]["sections"]
            self.assertEqual(len(sections), 23)
            self.assertEqual([s["id"] for s in sections], [i for i, _ in REPORT_SECTIONS])
            # Same canonical report object rendered to each format.
            paths = write_integrated_reports(report, out_dir=Path(tmp) / "out", formats=("json", "md", "xlsx", "html"))
            for fmt in ("json", "md", "xlsx", "html"):
                self.assertTrue(Path(paths[fmt]).exists())
            disk = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
            self.assertEqual(disk["integrated"]["executive_summary"]["coverage"], report["integrated"]["executive_summary"]["coverage"])
            md = Path(paths["md"]).read_text(encoding="utf-8")
            for index, title in REPORT_SECTIONS:
                self.assertIn(f"## {index}. {title}", md)
            html_text = Path(paths["html"]).read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", html_text)
            self.assertIn('id="report-search"', html_text)
            self.assertIn("data-section-toggle", html_text)
            self.assertIn('class="sortable"', html_text)
            with zipfile.ZipFile(paths["xlsx"]) as archive:
                names = archive.namelist()
                self.assertTrue(any("xl/worksheets/sheet" in name for name in names))
                workbook = archive.read("xl/workbook.xml").decode("utf-8")
                self.assertIn("Executive Summary", workbook)
                self.assertIn("Provenance", workbook)
            # Explicit export produces the same JSON content.
            exported = export_integrated_report(report, Path(tmp) / "explicit.json", "json")
            self.assertEqual(json.loads(exported.read_text(encoding="utf-8"))["schema_version"], INTEGRATED_SCHEMA)

    def test_coverage_funnel_renders_nav_from_structured_denominators(self):
        report = copy.deepcopy(self._default_report)
        report["integrated"]["coverage"]["denominators"] = {
            "total_accounting_nav": {"nav": 1234.5, "source": "base"},
            "accessible_nav": {"nav": 1000.0, "source": "computed"},
            "unsurfaced_nav": {"nav": None, "source": "not_surfaced_in_inputs"},
            "definitions": {"total_accounting_nav": "documentation"},
            "reconciliation": {"checks": [], "reconciles": True},
        }
        report["integrated"]["coverage"]["funnel"] = {
            "order": ["accounting_identification"],
            "stages": {
                "accounting_identification": {
                    "issuers_total": 10,
                    "issuers": 8,
                    "available_issuers": 7,
                    "partial_issuers": 1,
                    "nav": 800.0,
                    "nav_fraction": 0.8,
                    "available_nav_fraction": 0.7,
                    "by_denominator": {"total_accounting_nav": {"nav_fraction": 0.8}},
                }
            },
        }
        markdown = render_integrated_markdown(report)
        section = markdown.split("## 7. Coverage funnel and missing-evidence root causes", 1)[1].split("## 8.", 1)[0]
        self.assertIn("| total_accounting_nav | 1,234.50 |", section)
        self.assertIn("| accessible_nav | 1,000.00 |", section)
        self.assertIn("| unsurfaced_nav | n/a |", section)
        self.assertNotIn("| definitions |", section)
        self.assertNotIn("| reconciliation |", section)
        self.assertIn(
            "| accounting_identification | 8 | 10 | 7 | 1 | 800.00 | 80.00% | 70.00% |",
            section,
        )
        self.assertNotIn("by_denominator", section)

    def test_strategic_groups_render_human_readable_concentration_tables(self):
        report = copy.deepcopy(self._default_report)
        groups = report["integrated"]["strategic_groups"]
        groups["asset_class_targets"] = {"equities": 0.8, "cash": 0.2}
        groups["concentration"] = {
            "factor_exposure": [
                {
                    "factor": "consumer_demand",
                    "gross_exposure": 0.12,
                    "net_exposure": 0.05,
                    "overlapping_share": 0.07,
                    "positions_count": 2,
                    "positions": ["issuer:one", "issuer:two"],
                }
            ],
            "coverage": {"positions_with_factor_data": 2, "positions": 3, "factor_data_source": "shared_dependency_graph"},
            "unmapped_share_of_nav": 0.01,
            "severe_scenarios": {"severe_equity_crash": {"portfolio_return": -0.2, "coverage": 0.9}},
            "marginal_impacts": {"note": "Marginal impact note."},
            "note": "Concentration note.",
        }
        markdown = render_integrated_markdown(report)
        section = markdown.split("## 10. Industry and strategic groups", 1)[1].split("## 11.", 1)[0]
        self.assertIn("| equities | 80.00% |", section)
        self.assertIn("Factor-data coverage: 2/3 positions (shared_dependency_graph); unmapped share of NAV: 1.00%.", section)
        self.assertIn("| consumer_demand | 12.00% | 5.00% | 7.00% | 2 | issuer:one, issuer:two |", section)
        self.assertIn("| severe equity crash | -20.00% | 90.00% |", section)
        self.assertNotIn("factor_exposure=", section)
        self.assertNotIn("{'", section)
        self.assertNotIn("[{", section)

    def test_rendered_reports_do_not_expose_raw_object_representations(self):
        report = copy.deepcopy(self._default_report)
        report["integrated"]["risk"]["covariance"] = {
            "status": "estimated",
            "matrix": [[1.0, 0.2], [0.2, 1.0]],
            "nested": {"asset_order": ["A", "B"], "metadata": {"source": "recorded"}},
        }
        markdown = render_integrated_markdown(report)
        html_text = render_integrated_html(report)
        for pattern in ("{'", "[{", "}]", "': '", '": "'):
            self.assertNotIn(pattern, markdown)
            self.assertNotIn(pattern, html_text)
        self.assertIn("status: estimated; matrix: 2 item(s); nested: 2 entries", markdown)

    def test_portfolio_sources_breakdown_shows_each_source_and_combined(self):
        report = self._default_report
        block = report["integrated"]["portfolio_sources"]
        self.assertEqual(block["grouping"], "broker")
        sources = {row["source"]: row for row in block["sources"]}
        self.assertIn("ibkr", sources)
        self.assertIn("etoro", sources)
        combined = block["combined"]
        self.assertEqual(combined["label"], "Combined")
        self.assertAlmostEqual(combined["nav"], report["integrated"]["executive_summary"]["nav"], places=2)
        self.assertAlmostEqual(sum(row["nav"] for row in block["sources"]), combined["nav"], places=2)
        self.assertAlmostEqual(sum(row["share_of_combined_nav"] for row in block["sources"]), 1.0, places=4)
        for row in block["sources"]:
            self.assertIn("asset_classes", row)
            self.assertIn("nav", row)
        holdings = block["holdings"]
        self.assertTrue(any(row["source"] == "ibkr" for row in holdings))
        self.assertTrue(any(row["source"] == "etoro" for row in holdings))
        # Broker accounts provenance is populated from the canonical dict form.
        accounts = report["integrated"]["inputs_and_provenance"]["broker_accounts"]
        self.assertGreaterEqual(len(accounts), 2)
        self.assertTrue(any(row.get("broker") == "ibkr" for row in accounts))
        markdown = render_integrated_markdown(report)
        section = markdown.split("## 3. Portfolio sources and combined breakdown", 1)[1].split("## 4.", 1)[0]
        self.assertIn("IBKR", section)
        self.assertIn("eToro", section)
        self.assertIn("Combined", section)
        self.assertIn("Asset-class mix by source", section)
        self.assertIn("Holdings by source", section)
        html_text = render_integrated_html(report)
        self.assertIn("Combined NAV", html_text)
        self.assertIn("IBKR NAV", html_text)
        self.assertIn("eToro NAV", html_text)

    def test_estimate_only_plans_without_executing_new_research_or_ai(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self._build(
                tmp,
                offline=False,
                estimate_only=True,
                budget_eur=100.0,
                research_depth="deep",
            )
            self.assertEqual(report["status"], "estimate_only")
            execution = report["integrated"]["research"]["execution"]
            self.assertTrue(execution.get("estimate_only"))
            self.assertEqual(execution.get("estimated_spent_eur") or 0.0, 0.0)
            self.assertIn("no new research or AI expenditure", execution.get("note") or "")
            plan = report["integrated"]["research"]["plan"]
            self.assertEqual(plan["summary"]["budget_eur"], 100.0)
            self.assertGreater(plan["summary"]["planned_research_count"], 0)
            self.assertGreater(plan["summary"]["estimated_expenditure_eur"], 0.0)
            self.assertIn("## 6. Research plan and automatic acquisition", render_integrated_markdown(report))

    def test_research_plan_is_shared_and_deduplicates_economic_issuers(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self._build(tmp, offline=True, research_depth="cached")
            plan = report["integrated"]["research"]["plan"]
            issuers = [row.get("issuer_id") or row.get("ticker") for row in plan.get("issuers") or []]
            self.assertEqual(len(issuers), len(set(issuers)))
            self.assertEqual(plan.get("summary", {}).get("estimated_expenditure_eur"), 0.0)
            self.assertEqual(plan.get("summary", {}).get("estimated_ai_calls"), 0)

    def test_user_specified_strategic_mode_is_surfaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self._build(
                tmp,
                offline=True,
                mode="user_specified_target",
                user_target={"equities": 0.5, "ranges": {"equities": {"lower": 0.4, "upper": 0.6}}, "hard": True},
            )
            strategic = report["integrated"]["strategic_allocation"]
            self.assertEqual(strategic.get("mode"), "user_specified_target")
            self.assertEqual(strategic.get("integration_semantic"), "user_specified_target_allocation")
            self.assertIn("equity_band", strategic)
            self.assertIn("gaps", strategic)

    def test_stress_is_explicitly_unavailable_without_market_data_and_limitations_surfaced(self):
        report = self._default_report
        self.assertEqual(report["integrated"]["stress"]["status"], "unavailable")
        limitations = report["integrated"]["limitations"]
        self.assertTrue(any("stress testing is unavailable" in item.lower() for item in limitations))

    def test_cli_parser_exposes_required_unified_flags(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "portfolio",
                "analyze",
                "--latest",
                "--research-depth",
                "auto",
                "--budget",
                "25",
                "--base-currency",
                "EUR",
                "--format",
                "json",
                "--report",
                "/tmp/report.json",
                "--mode",
                "strategic_soft_preference",
                "--scenario",
                "equity_decline_20",
                "--plan-only",
            ]
        )
        self.assertEqual(args.portfolio_command, "analyze")
        self.assertEqual(args.research_depth, "auto")
        self.assertEqual(args.budget_eur, 25.0)
        self.assertEqual(args.mode, "strategic_soft_preference")
        self.assertEqual(args.scenario, ["equity_decline_20"])
        self.assertTrue(args.estimate_only)
        self.assertEqual(args.portfolio_format, "json")
        self.assertEqual(args.report, "/tmp/report.json")

    def test_cli_portfolio_analyze_defaults_to_online_and_ai_with_opt_out(self):
        parser = build_parser()
        defaults = parser.parse_args(["portfolio", "analyze", "--latest"])
        self.assertFalse(defaults.portfolio_offline)
        self.assertTrue(defaults.portfolio_ai)
        self.assertEqual(defaults.budget_eur, 3.0)
        disabled = parser.parse_args(["portfolio", "analyze", "--latest", "--offline", "--no-ai"])
        self.assertTrue(disabled.portfolio_offline)
        self.assertFalse(disabled.portfolio_ai)
        legacy_online = parser.parse_args(["portfolio", "analyze", "--latest", "--allow-network"])
        self.assertFalse(legacy_online.portfolio_offline)

    def test_selective_invalidation_in_reproducibility(self):
        plan = self._default_report["integrated"]["reproducibility"]["selective_invalidation"]
        self.assertTrue(plan["never_deletes_shared_caches"])
        self.assertTrue(all(plan["company_research_reusable_by_issuer"].values()))
        self.assertNotIn("ai_role:management", plan["ai_cache"]["reanalysis_required_roles"])
        self.assertIn("ai_role:management", plan["ai_cache"]["reusable_roles"])

    def test_interactive_html_is_standalone_and_contains_all_sections(self):
        rendered = render_integrated_html(self._default_report)
        self.assertTrue(rendered.startswith("<!DOCTYPE html>"))
        self.assertIn("<style>", rendered)
        self.assertIn("<script>", rendered)
        self.assertNotIn("<link", rendered)
        self.assertNotIn('src="http', rendered)
        self.assertIn('id="report-search"', rendered)
        self.assertIn('id="expand-all"', rendered)
        self.assertIn("data-section-toggle", rendered)
        self.assertIn('class="sortable"', rendered)
        for _index, title in REPORT_SECTIONS:
            self.assertIn(title, rendered)
        self.assertIn("Integrated portfolio analysis", rendered)

    def test_cli_portfolio_analyze_prints_only_file_paths_and_writes_interactive_html(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from unittest import mock

        from invest import cli

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "out"
            report_path = root / "reports" / "analysis.md"
            args = build_parser().parse_args(
                [
                    "portfolio",
                    "analyze",
                    "--latest",
                    "--offline",
                    "--format",
                    "markdown",
                    "--report",
                    str(report_path),
                    "--out-dir",
                    str(out_dir),
                ]
            )
            with (
                mock.patch("invest.cli._portfolio_inputs", return_value=(self._portfolio, self._computed)),
                mock.patch("invest.cli.economic_factor_exposure_analysis", return_value=None),
                mock.patch("invest.portfolio.integrated.build_integrated_analysis", return_value=self._default_report),
                redirect_stdout(StringIO()) as out,
                redirect_stderr(StringIO()),
            ):
                cli._handle_portfolio_analyze(args)
            stdout = out.getvalue()
            expected = (
                out_dir / "portfolio-analyze.json",
                out_dir / "portfolio-analyze.md",
                out_dir / "portfolio-analyze.xlsx",
                out_dir / "portfolio-analyze.html",
                report_path,
                report_path.with_suffix(".html"),
            )
            self.assertIn("Report files generated:", stdout)
            for path in expected:
                self.assertTrue(path.is_file(), path)
                self.assertIn(cli._report_path_uri(path), stdout)
            self.assertNotIn("# Integrated portfolio analysis", stdout)
            sibling_html = report_path.with_suffix(".html").read_text(encoding="utf-8")
            self.assertIn("<!DOCTYPE html>", sibling_html)
            self.assertIn('id="report-search"', sibling_html)
            self.assertIn('class="sortable"', sibling_html)


if __name__ == "__main__":
    unittest.main()
