"""Milestone 7.4 WP14 — unified integrated analysis and rendering tests."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock
from urllib.parse import quote, unquote

from invest.cli import build_parser
from invest.portfolio.accounting import compute_portfolio
from invest.portfolio.integrated import (
    INTEGRATED_SCHEMA,
    REPORT_SECTIONS,
    _scoped_research_ai_budget,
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

    def _report_with_research_link(self, tmp):
        """Default report copy with RMS.PA tickers in link-bearing sections."""
        report = copy.deepcopy(self._default_report)
        research_dir = Path(tmp) / "research"
        research_dir.mkdir(parents=True, exist_ok=True)
        research_file = research_dir / "rms.pa.html"
        research_file.write_text("<html>individual research</html>", encoding="utf-8")
        report["integrated"]["research_links"] = {
            "RMS.PA": str(research_file),
            "RMS": str(research_file),
            "ISSUER:RMS": str(research_file),
        }
        holdings = report["integrated"]["portfolio_sources"].setdefault("holdings", [])
        if holdings:
            holdings[0]["symbol"] = "RMS.PA"
        else:
            holdings.append({"source_label": "IBKR", "symbol": "RMS.PA", "name": "Hermes"})
        plan_issuers = report["integrated"]["research"]["plan"].setdefault("issuers", [])
        if plan_issuers:
            plan_issuers[0].update({"issuer_id": "RMS.PA", "ticker": "RMS.PA", "symbol": "RMS.PA"})
        else:
            plan_issuers.append({"issuer_id": "RMS.PA", "ticker": "RMS.PA", "symbol": "RMS.PA"})
        per_issuer = report["integrated"]["company_findings"].setdefault("per_issuer", [])
        if per_issuer:
            per_issuer[0].update({"issuer_id": "RMS.PA", "ticker": "RMS.PA"})
        else:
            per_issuer.append({"issuer_id": "RMS.PA", "ticker": "RMS.PA"})
        assessments = report["integrated"]["fundamental_scenarios"].setdefault("security_assessments", [])
        if assessments:
            assessments[0].update({"issuer_id": "RMS.PA", "ticker": "RMS.PA"})
        else:
            assessments.append({"issuer_id": "RMS.PA", "ticker": "RMS.PA", "expected_return_bounded": {}})
        valuation_rows = report["integrated"]["valuation"].setdefault("rows", [])
        if valuation_rows:
            valuation_rows[0].update({"issuer_id": "RMS.PA", "ticker": "RMS.PA"})
        else:
            valuation_rows.append({"issuer_id": "RMS.PA", "ticker": "RMS.PA"})
        er_rows = report["integrated"]["expected_returns"].setdefault("rows", [])
        if er_rows:
            er_rows[0].update({"issuer_id": "RMS.PA", "ticker": "RMS.PA"})
        else:
            er_rows.append({"issuer_id": "RMS.PA", "ticker": "RMS.PA"})
        report["integrated"].setdefault("recommended_portfolio", {})["target_weights"] = [
            {"symbol": "RMS.PA", "current_weight": 0.1, "target_weight": 0.2, "delta_value_base": 100.0}
        ]
        return report, research_file

    @staticmethod
    def _relative_href(target, base_dir):
        rel = Path(os.path.relpath(str(Path(target).resolve()), str(Path(base_dir).resolve()))).as_posix()
        href = rel if rel.startswith(("./", "../")) else f"./{rel}"
        return quote(href, safe="/._-~")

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
        header = html_text.split("<header", 1)[1].split("</header>", 1)[0]
        self.assertIn("Portfolio value", header)
        self.assertNotIn("IBKR", header)
        sources_html = html_text.split('id="section-where-your-money-is-held"', 1)[1].split("<details", 1)[0]
        self.assertIn("IBKR", sources_html)
        self.assertIn("eToro", sources_html)
        self.assertIn("<meter", sources_html)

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
        order = [
            "investment-decision", "where-your-money-is-held", "shared-economic-exposures",
            "holdings-and-research", "proposed-weight-changes",
        ]
        offsets = [rendered.index(f'id="section-{name}"') for name in order]
        self.assertEqual(offsets, sorted(offsets))
        generated = self._default_report["integrated"]["reproducibility"]["generated_at_utc"]
        header = rendered.split("<header", 1)[1].split("</header>", 1)[0]
        self.assertIn(f'<time datetime="{generated}">', header)
        self.assertIn("Portfolio as of", header)
        self.assertNotIn("Research coverage", header)
        nav = rendered.split('<nav class="sidebar"', 1)[1].split("</nav>", 1)[0]
        self.assertNotIn("Inputs and provenance", nav)
        self.assertIn("Technical appendix", nav)
        appendix = rendered.split('id="section-technical-appendix"', 1)[1]
        self.assertIn('<details class="report-detail technical-detail"><summary>2. Inputs and provenance</summary>', appendix)
        self.assertIn('<details class="report-detail technical-detail"><summary>4. Accounting and NAV reconciliation</summary>', appendix)
        risk = rendered.split('id="section-portfolio-risk-and-stress-tests"', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("Risk and decision auditability", risk.split("<details", 1)[0])
        self.assertIn("Risk and decision auditability", risk.split("<details", 1)[1])

    def test_investor_stress_displays_percent_units_without_scaling_twice(self):
        report = copy.deepcopy(self._default_report)
        report["integrated"]["stress"]["scenarios"] = {
            "example": {"label": "Market shock", "applicable": True, "loss_pct_nav": 4.2, "unresolved_exposure_pct_nav": 12.5},
            "inapplicable": {"label": "Not applicable test", "applicable": False, "loss_pct_nav": 1.0},
        }
        risk = render_integrated_html(report).split('id="section-portfolio-risk-and-stress-tests"', 1)[1].split("<details", 1)[0]
        self.assertIn("Market shock", risk)
        self.assertIn("4.20%", risk)
        self.assertIn("12.50%", risk)
        self.assertNotIn("Not applicable test", risk)

    def test_ticker_links_render_in_markdown_and_html_with_relative_hrefs(self):
        with tempfile.TemporaryDirectory() as tmp:
            report, research_file = self._report_with_research_link(tmp)
            out_dir = Path(tmp) / "out"
            href = self._relative_href(research_file, out_dir)
            self.assertTrue(href.startswith("../"))
            expected_link = f"[RMS.PA]({href})"

            markdown = render_integrated_markdown(report, link_base_dir=out_dir)
            self.assertIn(expected_link, markdown)
            section_starts = {
                3: ("## 3. Portfolio sources and combined breakdown", "## 4."),
                6: ("## 6. Research plan and automatic acquisition", "## 7."),
                8: ("## 8. Company findings", "## 9."),
                11: ("## 11. Fundamental scenarios", "## 12."),
                12: ("## 12. Valuation ranges", "## 13."),
                13: ("## 13. Expected returns", "## 14."),
                19: ("## 19. Recommended portfolio and security weights", "## 20."),
            }
            for number, (start, end) in section_starts.items():
                section = markdown.split(start, 1)[1].split(end, 1)[0]
                self.assertIn(expected_link, section, f"§{number} missing research link")

            report["integrated"]["investor_holdings"]["rows"].append({"issuer_id": "RMS.PA", "ticker": "RMS.PA", "name": "Hermès"})
            html_text = render_integrated_html(report, link_base_dir=out_dir)
            self.assertIn(f'href="{href}"', html_text)
            self.assertIn(f'<a href="{href}">RMS.PA</a>', html_text)
            holdings_html = html_text.split('id="section-holdings-and-research"', 1)[1].split("</section>", 1)[0]
            self.assertIn(f'class="holding-research-link" href="{href}"', holdings_html)
            self.assertIn(">View research</a>", holdings_html)
            self.assertIn('data-label="Weight"', holdings_html)

            # Without research_links the output is the plain label, exactly as before.
            report["integrated"]["research_links"] = {}
            plain = render_integrated_markdown(report, link_base_dir=out_dir)
            self.assertNotIn(expected_link, plain)
            self.assertNotIn("[RMS.PA](", plain)
            self.assertIn("| RMS.PA |", plain)
            self.assertIn("**RMS.PA**", plain)
            no_links_html = render_integrated_html(report, link_base_dir=out_dir)
            self.assertNotIn('class="holding-research-link"', no_links_html)

    def test_ticker_link_path_with_spaces_and_hash_is_url_encoded(self):
        with tempfile.TemporaryDirectory() as tmp:
            report, _research_file = self._report_with_research_link(tmp)
            spaced_dir = Path(tmp) / "my research #1"
            spaced_dir.mkdir(parents=True)
            spaced_file = spaced_dir / "rms file.html"
            spaced_file.write_text("<html>individual research</html>", encoding="utf-8")
            report["integrated"]["research_links"] = {"RMS.PA": str(spaced_file), "ISSUER:RMS.PA": str(spaced_file)}
            out_dir = Path(tmp) / "out"
            href = self._relative_href(spaced_file, out_dir)
            self.assertIn("%23", href)
            self.assertIn("%20", href)
            self.assertNotIn(" ", href)
            self.assertNotIn("#", href.split("/")[-1].replace("%23", ""))

            markdown = render_integrated_markdown(report, link_base_dir=out_dir)
            self.assertIn(f"[RMS.PA]({href})", markdown)
            self.assertNotIn("[RMS.PA](../my research #1/rms file.html)", markdown)
            # The encoded href resolves back to the real file.
            self.assertEqual((out_dir / unquote(href)).resolve(), spaced_file.resolve())

            html_text = render_integrated_html(report, link_base_dir=out_dir)
            self.assertIn(f'href="{href}"', html_text)
            self.assertIn(f'<a href="{href}">RMS.PA</a>', html_text)

    def test_research_link_relative_stored_path_resolves_against_cwd_first(self):
        with tempfile.TemporaryDirectory() as seed_tmp:
            report, _research_file = self._report_with_research_link(seed_tmp)
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as cwd_tmp:
            spaced_dir = Path(cwd_tmp) / "dir with #"
            spaced_dir.mkdir(parents=True)
            spaced_file = spaced_dir / "rel file.html"
            spaced_file.write_text("<html>relative research</html>", encoding="utf-8")
            stored = spaced_file.resolve().relative_to(Path.cwd().resolve()).as_posix()
            report["integrated"]["research_links"] = {"RMS.PA": stored}
            with tempfile.TemporaryDirectory() as tmp:
                out_dir = Path(tmp) / "out"
                href = self._relative_href(spaced_file, out_dir)
                markdown = render_integrated_markdown(report, link_base_dir=out_dir)
                self.assertIn(f"[RMS.PA]({href})", markdown)
                self.assertEqual((out_dir / unquote(href)).resolve(), spaced_file.resolve())

    def test_suffixed_tickers_sharing_base_do_not_cross_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = copy.deepcopy(self._default_report)
            research_dir = Path(tmp) / "research"
            research_dir.mkdir(parents=True)
            file_a = research_dir / "brk.a.html"
            file_b = research_dir / "brk.b.html"
            file_a.write_text("<html>BRK.A research</html>", encoding="utf-8")
            file_b.write_text("<html>BRK.B research</html>", encoding="utf-8")
            report["integrated"]["research_links"] = {"BRK.A": str(file_a), "BRK.B": str(file_b)}
            holdings = report["integrated"]["portfolio_sources"].setdefault("holdings", [])
            holdings[:] = [
                {"source_label": "IBKR", "symbol": "BRK.A", "name": "Berkshire A"},
                {"source_label": "IBKR", "symbol": "BRK.B", "name": "Berkshire B"},
                {"source_label": "IBKR", "symbol": "BRK", "name": "Berkshire base"},
            ]
            out_dir = Path(tmp) / "out"
            href_a = self._relative_href(file_a, out_dir)
            href_b = self._relative_href(file_b, out_dir)
            markdown = render_integrated_markdown(report, link_base_dir=out_dir)
            self.assertIn(f"[BRK.A]({href_a})", markdown)
            self.assertIn(f"[BRK.B]({href_b})", markdown)
            self.assertNotIn("[BRK](", markdown)
            self.assertIn("| BRK |", markdown)
            self.assertNotIn(f"[BRK.A]({href_b})", markdown)
            self.assertNotIn(f"[BRK.B]({href_a})", markdown)

    def test_export_and_write_resolve_links_for_each_output_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            report, research_file = self._report_with_research_link(tmp)

            out_dir = Path(tmp) / "a" / "out"
            paths = write_integrated_reports(report, out_dir=out_dir, formats=("md", "html", "text"))
            for fmt in ("md", "html", "text"):
                written = Path(paths[fmt])
                self.assertTrue(written.is_file(), written)
                href = self._relative_href(research_file, written.parent)
                text = written.read_text(encoding="utf-8")
                if fmt == "html":
                    self.assertIn(f'href="{href}"', text)
                else:
                    self.assertIn(f"[RMS.PA]({href})", text)
                # The relative href really resolves from the written file's directory.
                self.assertEqual((written.parent / href).resolve(), research_file.resolve())

            explicit_md = Path(tmp) / "b" / "deep" / "deeper" / "analysis.md"
            exported = export_integrated_report(report, explicit_md, "markdown")
            href = self._relative_href(research_file, exported.parent)
            self.assertIn(f"[RMS.PA]({href})", exported.read_text(encoding="utf-8"))
            self.assertEqual((exported.parent / href).resolve(), research_file.resolve())

            explicit_html = Path(tmp) / "elsewhere" / "analysis.html"
            exported_html = export_integrated_report(report, explicit_html, "html")
            html_href = self._relative_href(research_file, exported_html.parent)
            self.assertIn(f'href="{html_href}"', exported_html.read_text(encoding="utf-8"))
            self.assertEqual((exported_html.parent / html_href).resolve(), research_file.resolve())

            # Hrefs differ per output location (not one hard-coded relative path).
            self.assertNotEqual(self._relative_href(research_file, out_dir), href)

    def test_economic_exposure_diagram_in_markdown_and_html(self):
        report = copy.deepcopy(self._default_report)
        report["integrated"]["economic_exposure"]["factors"]["factor_exposure_rows"] = [
            {
                "factor_id": "interest_rates",
                "label": "Interest rates",
                "allocated_exposure_base": 1000.0,
                "allocated_exposure_pct_nav": 0.05,
                "positions": [
                    {"symbol": "RMS.PA", "allocated_exposure_base": 600.0},
                    {"symbol": "SAP", "allocated_exposure_base": 400.0},
                ],
            },
            {
                "factor_id": "consumer_demand",
                "label": "Consumer demand",
                "allocated_exposure_base": 800.0,
                "allocated_exposure_pct_nav": 0.04,
                "positions": [{"symbol": "RMS.PA", "allocated_exposure_base": 800.0}],
            },
        ]

        markdown = render_integrated_markdown(report)
        section9 = markdown.split("## 9. Economic exposure and dependency graph", 1)[1].split("## 10.", 1)[0]
        self.assertIn("```mermaid", section9)
        self.assertIn("flowchart LR", section9)
        self.assertIn("Shared factor exposures", section9)
        self.assertIn("not independent risks", section9)

        no_diagrams = render_integrated_markdown(report, include_diagrams=False)
        self.assertNotIn("```mermaid", no_diagrams)

        html_text = render_integrated_html(report)
        self.assertNotIn("language-mermaid", html_text)
        self.assertNotIn("```mermaid", html_text)
        self.assertNotIn('src="http', html_text)
        section9_html = html_text.split('id="section-shared-economic-exposures"', 1)[1].split("<details", 1)[0]
        self.assertIn("Consumer demand", section9_html)
        self.assertIn("SAP", section9_html)
        self.assertNotIn("<path", section9_html)

        # Absent factor rows -> no diagram in either format.
        report["integrated"]["economic_exposure"]["factors"]["factor_exposure_rows"] = []
        self.assertNotIn("```mermaid", render_integrated_markdown(report).split("## 10.", 1)[0].split("## 9.", 1)[1])
        self.assertNotIn("Consumer demand", render_integrated_html(report).split('id="section-shared-economic-exposures"', 1)[1].split("<details", 1)[0])

    def test_no_paid_ai_without_client_defers_research_without_acquisition(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch("invest.analysis.orchestrator.analyze_ticker") as analyze_mock,
                mock.patch("invest.portfolio.research_orchestration._acquire_analyses") as orch_acquire_mock,
                mock.patch("invest.portfolio.decision_engine._acquire_analyses") as decision_acquire_mock,
            ):
                report = self._build(
                    tmp,
                    offline=False,
                    ai_client=None,
                    budget_eur=100.0,
                    research_depth="deep",
                )
            analyze_mock.assert_not_called()
            orch_acquire_mock.assert_not_called()
            decision_acquire_mock.assert_not_called()
            self.assertNotEqual(report.get("status"), "estimate_only")
            execution = report["integrated"]["research"]["execution"]
            self.assertEqual(execution.get("estimated_spent_eur") or 0.0, 0.0)
            self.assertGreater((execution.get("summary") or {}).get("deferred_budget") or 0, 0)
            self.assertEqual(report["integrated"]["reproducibility"]["research_budget_eur"], 0.0)
            self.assertEqual(report["integrated"]["research"]["plan"]["summary"]["budget_eur"], 0.0)

    def test_factor_exposure_recomputed_after_research_and_falls_back_on_error(self):
        from invest.portfolio import integrated as integrated_module

        fresh = {
            "status": "computed_fresh",
            "factor_exposures": {
                "fresh_factor": {
                    "label": "Fresh factor",
                    "allocated_exposure_base": 10.0,
                    "allocated_exposure_pct_nav": 0.01,
                    "positions": [{"symbol": "RMS.PA", "allocated_exposure_base": 10.0}],
                }
            },
        }
        pre_supplied = {
            "status": "pre_supplied",
            "factor_exposures": {
                "old_factor": {"label": "Old factor", "allocated_exposure_base": 1.0, "allocated_exposure_pct_nav": 0.001, "positions": []}
            },
        }
        original_execute = integrated_module.execute_research_plan

        def _fake_execute(plan, **kwargs):
            result = dict(original_execute(plan, **kwargs))
            summary = dict(result.get("summary") or {})
            summary["researched"] = 1
            result["summary"] = summary
            issuers = [dict(row) if isinstance(row, dict) else row for row in (result.get("issuers") or [])]
            if issuers:
                issuers[0] = {**issuers[0], "status": "researched"}
            result["issuers"] = issuers
            return result

        captured: dict = {}

        def _fake_decision(*args, **kwargs):
            captured.update(kwargs)
            captured["args_factor"] = kwargs.get("factor_analysis")
            return copy.deepcopy(self._default_report)

        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(integrated_module, "execute_research_plan", side_effect=_fake_execute),
                mock.patch.object(integrated_module, "economic_factor_exposure_analysis", return_value=fresh) as fresh_mock,
                mock.patch.object(integrated_module, "build_decision_report", side_effect=_fake_decision),
            ):
                report = self._build(
                    tmp,
                    offline=True,
                    factor_analysis=copy.deepcopy(pre_supplied),
                    market_data={"prices": {}},
                )
            fresh_mock.assert_called_once()
            self.assertEqual(captured.get("args_factor"), fresh)
            factors = report["integrated"]["economic_exposure"]["factors"]
            self.assertEqual(factors.get("status"), "computed_fresh")
            self.assertIn("fresh_factor", factors.get("factor_exposures") or {})
            self.assertNotIn("old_factor", factors.get("factor_exposures") or {})

        captured.clear()
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(integrated_module, "execute_research_plan", side_effect=_fake_execute),
                mock.patch.object(
                    integrated_module,
                    "economic_factor_exposure_analysis",
                    side_effect=RuntimeError("fresh factor boom"),
                ),
                mock.patch.object(integrated_module, "build_decision_report", side_effect=_fake_decision),
            ):
                report = self._build(
                    tmp,
                    offline=True,
                    factor_analysis=copy.deepcopy(pre_supplied),
                    market_data={"prices": {}},
                )
            self.assertEqual(captured.get("args_factor"), pre_supplied)
            factors = report["integrated"]["economic_exposure"]["factors"]
            self.assertEqual(factors.get("status"), "pre_supplied")
            self.assertIn("old_factor", factors.get("factor_exposures") or {})

    def test_factor_exposure_recomputed_with_cached_analyses_without_market_data(self):
        from invest.portfolio import integrated as integrated_module

        fresh = {
            "status": "computed_fresh_cached",
            "factor_exposures": {
                "fresh_factor": {
                    "label": "Fresh factor",
                    "allocated_exposure_base": 10.0,
                    "allocated_exposure_pct_nav": 0.01,
                    "positions": [{"symbol": "RMS.PA", "allocated_exposure_base": 10.0}],
                }
            },
        }
        pre_supplied = {
            "status": "pre_supplied",
            "factor_exposures": {
                "old_factor": {"label": "Old factor", "allocated_exposure_base": 1.0, "allocated_exposure_pct_nav": 0.001, "positions": []}
            },
        }
        original_map = integrated_module._analysis_map_for_positions

        def _fake_map(computed_arg, exec_analyses, provided=None):
            result = dict(original_map(computed_arg, exec_analyses, provided) or {})
            result["__fresh_factor_probe__"] = {"ticker": "__fresh_factor_probe__"}
            return result

        captured: dict = {}

        def _fake_decision(*args, **kwargs):
            captured.update(kwargs)
            return copy.deepcopy(self._default_report)

        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(integrated_module, "_analysis_map_for_positions", side_effect=_fake_map),
                mock.patch.object(integrated_module, "economic_factor_exposure_analysis", return_value=fresh) as fresh_mock,
                mock.patch.object(integrated_module, "build_decision_report", side_effect=_fake_decision),
            ):
                # Cached-only offline execution (researched=0) and no market
                # data file: a non-empty analysis map alone must trigger the
                # recompute and replace the pre-supplied factor analysis.
                report = self._build(
                    tmp,
                    offline=True,
                    factor_analysis=copy.deepcopy(pre_supplied),
                    market_data=None,
                )
            fresh_mock.assert_called_once()
            call_args = fresh_mock.call_args.args
            self.assertTrue(call_args[2])
            self.assertIsNone(call_args[3])
            self.assertEqual(captured.get("factor_analysis"), fresh)
            factors = report["integrated"]["economic_exposure"]["factors"]
            self.assertEqual(factors.get("status"), "computed_fresh_cached")
            self.assertIn("fresh_factor", factors.get("factor_exposures") or {})
            self.assertNotIn("old_factor", factors.get("factor_exposures") or {})

    def test_stored_research_link_path_relative_to_cwd_when_under_cwd(self):
        from invest.portfolio.integrated import _stored_research_link_path

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
            inside = Path(tmp) / "portfolio_companies" / "rms.pa.html"
            inside.parent.mkdir(parents=True)
            inside.write_text("<html>x</html>", encoding="utf-8")
            stored = _stored_research_link_path(str(inside.resolve()))
            self.assertFalse(Path(stored).is_absolute())
            self.assertNotIn("\\", stored)
            self.assertEqual(Path(stored).resolve(), inside.resolve())
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "rms.pa.html"
            outside.write_text("<html>x</html>", encoding="utf-8")
            stored = _stored_research_link_path(str(outside.resolve()))
            self.assertTrue(Path(stored).is_absolute())
            self.assertEqual(Path(stored).resolve(), outside.resolve())

    def test_mapping_and_malformed_factor_rows_do_not_break_diagrams(self):
        report = copy.deepcopy(self._default_report)
        valid_row = {
            "factor_id": "interest_rates",
            "label": "Interest rates",
            "allocated_exposure_base": 1000.0,
            "allocated_exposure_pct_nav": 0.05,
            "positions": [{"symbol": "RMS.PA", "allocated_exposure_base": 600.0}],
        }
        # Factors-by-id mapping form is passed through to the diagram helper.
        report["integrated"]["economic_exposure"]["factors"]["factor_exposure_rows"] = {"interest_rates": valid_row}
        markdown = render_integrated_markdown(report)
        section9 = markdown.split("## 9. Economic exposure and dependency graph", 1)[1].split("## 10.", 1)[0]
        self.assertIn("```mermaid", section9)
        self.assertIn("interest_rates", section9)
        html_text = render_integrated_html(report)
        self.assertIn("Interest rates", html_text.split('id="section-shared-economic-exposures"', 1)[1].split("<details", 1)[0])

        # Malformed rows are guarded: only the valid mapping row is diagrammed.
        report["integrated"]["economic_exposure"]["factors"]["factor_exposure_rows"] = ["bad", 123, None, valid_row]
        markdown = render_integrated_markdown(report)
        section9 = markdown.split("## 9. Economic exposure and dependency graph", 1)[1].split("## 10.", 1)[0]
        self.assertIn("interest_rates", section9)
        html_text = render_integrated_html(report)
        self.assertIn("Interest rates", html_text.split('id="section-shared-economic-exposures"', 1)[1].split("<details", 1)[0])

    def test_build_stores_research_links_map(self):
        links = self._default_report["integrated"].get("research_links")
        self.assertIsInstance(links, dict)
        for path_text in links.values():
            self.assertTrue(Path(path_text).is_file())

    def test_research_ai_budget_is_scoped_and_restored(self):
        class FakeClient:
            budget_eur = 10.0
            spent_eur = 1.25

        client = FakeClient()
        with _scoped_research_ai_budget(client, 2.0):
            self.assertAlmostEqual(client.budget_eur, 3.25)
        self.assertAlmostEqual(client.budget_eur, 10.0)

        # An empty research cap blocks any new AI call during the research phase
        # without losing the remaining overall budget afterwards.
        with _scoped_research_ai_budget(client, 0.0):
            self.assertAlmostEqual(client.budget_eur, 1.25)
        self.assertAlmostEqual(client.budget_eur, 10.0)

        # Missing attributes are tolerated (e.g. lightweight test doubles).
        with _scoped_research_ai_budget(object(), 3.0):
            pass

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

    def test_partial_research_run_is_distinct_from_completed_report_and_reports_spend_basis(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self._build(tmp, offline=True, estimate_only=False, budget_eur=3.0)
        self.assertEqual(report["status"], "partial")
        execution = report["integrated"]["research"]["execution"]
        self.assertEqual(execution["status"], "partial")
        self.assertTrue(execution["note"] or execution["status"])
        self.assertIn("actual_spent_complete", execution)
        self.assertIn("stop_reason", execution)
        markdown = render_integrated_markdown(report)
        self.assertIn("Actual settled spend (EUR)", markdown)
        self.assertIn("Execution stop reason", markdown)
        self.assertIn("Research coverage contract", markdown)
        self.assertIn("Target-depth NAV achieved before run", markdown)
        self.assertIn("Target-depth NAV expected within budget (plan only)", markdown)
        plan_provenance = report["integrated"]["research"]["policy_version"]
        self.assertTrue(str(plan_provenance).startswith("research_importance_policy_v"))


if __name__ == "__main__":
    unittest.main()
