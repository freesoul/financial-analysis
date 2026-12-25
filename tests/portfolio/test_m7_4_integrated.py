"""Milestone 7.4 WP14 — unified integrated analysis and rendering tests."""

from __future__ import annotations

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
    render_integrated_markdown,
    write_integrated_reports,
)

ROOT = Path(__file__).resolve().parents[2]


def _portfolio():
    return json.loads((ROOT / "fixtures" / "synthetic" / "portfolio" / "synthetic_portfolio.json").read_text(encoding="utf-8"))


def _computed(portfolio):
    return compute_portfolio(portfolio, as_of=date(2026, 12, 25))


class IntegratedAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.portfolio = _portfolio()
        self.computed = _computed(self.portfolio)

    def test_report_has_all_22_sections_and_agrees_across_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                self.portfolio,
                self.computed,
                analyses_dir=Path(tmp) / "analyses",
                cache=Path(tmp) / "cache",
                as_of="2026-12-25",
                offline=True,
                estimate_only=True,
            )
            self.assertEqual(report["schema_version"], INTEGRATED_SCHEMA)
            self.assertEqual(report["view"], "analyze")
            self.assertEqual(report["command"], "analyze")
            sections = report["integrated"]["sections"]
            self.assertEqual(len(sections), 22)
            self.assertEqual([s["id"] for s in sections], [i for i, _ in REPORT_SECTIONS])
            # Same canonical report object rendered to each format.
            paths = write_integrated_reports(report, out_dir=Path(tmp) / "out", formats=("json", "md", "xlsx"))
            for fmt in ("json", "md", "xlsx"):
                self.assertTrue(Path(paths[fmt]).exists())
            disk = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
            self.assertEqual(disk["integrated"]["executive_summary"]["coverage"], report["integrated"]["executive_summary"]["coverage"])
            md = Path(paths["md"]).read_text(encoding="utf-8")
            for index, title in REPORT_SECTIONS:
                self.assertIn(f"## {index}. {title}", md)
            with zipfile.ZipFile(paths["xlsx"]) as archive:
                names = archive.namelist()
                self.assertTrue(any("xl/worksheets/sheet" in name for name in names))
                workbook = archive.read("xl/workbook.xml").decode("utf-8")
                self.assertIn("Executive Summary", workbook)
                self.assertIn("Provenance", workbook)
            # Explicit export produces the same JSON content.
            exported = export_integrated_report(report, Path(tmp) / "explicit.json", "json")
            self.assertEqual(json.loads(exported.read_text(encoding="utf-8"))["schema_version"], INTEGRATED_SCHEMA)

    def test_estimate_only_plans_without_executing_new_research_or_ai(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                self.portfolio,
                self.computed,
                analyses_dir=Path(tmp) / "analyses",
                cache=Path(tmp) / "cache",
                as_of="2026-12-25",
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
            self.assertIn("## 5. Research plan and automatic acquisition", render_integrated_markdown(report))

    def test_research_plan_is_shared_and_deduplicates_economic_issuers(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                self.portfolio,
                self.computed,
                analyses_dir=Path(tmp) / "analyses",
                cache=Path(tmp) / "cache",
                as_of="2026-12-25",
                offline=True,
                research_depth="cached",
            )
            plan = report["integrated"]["research"]["plan"]
            issuers = [row.get("issuer_id") or row.get("ticker") for row in plan.get("issuers") or []]
            self.assertEqual(len(issuers), len(set(issuers)))
            self.assertEqual(plan.get("summary", {}).get("estimated_expenditure_eur"), 0.0)
            self.assertEqual(plan.get("summary", {}).get("estimated_ai_calls"), 0)

    def test_user_specified_strategic_mode_is_surfaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                self.portfolio,
                self.computed,
                analyses_dir=Path(tmp) / "analyses",
                cache=Path(tmp) / "cache",
                as_of="2026-12-25",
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
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                self.portfolio,
                self.computed,
                analyses_dir=Path(tmp) / "analyses",
                cache=Path(tmp) / "cache",
                as_of="2026-12-25",
                offline=True,
            )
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

    def test_selective_invalidation_in_reproducibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = build_integrated_analysis(
                self.portfolio,
                self.computed,
                analyses_dir=Path(tmp) / "analyses",
                cache=Path(tmp) / "cache",
                as_of="2026-12-25",
                offline=True,
            )
            plan = report["integrated"]["reproducibility"]["selective_invalidation"]
            self.assertTrue(plan["never_deletes_shared_caches"])
            self.assertTrue(all(plan["company_research_reusable_by_issuer"].values()))
            self.assertNotIn("ai_role:management", plan["ai_cache"]["reanalysis_required_roles"])
            self.assertIn("ai_role:management", plan["ai_cache"]["reusable_roles"])


if __name__ == "__main__":
    unittest.main()
