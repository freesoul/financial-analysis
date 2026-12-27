"""Milestone 7.2E-I portfolio service tests (offline, deterministic)."""
# pylint: disable=missing-function-docstring, missing-class-docstring, import-outside-toplevel, too-many-locals, redefined-outer-name, consider-using-with

from __future__ import annotations

import copy
import json
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from invest.redflags.portfolio_service import (
    build_portfolio_report,
    public_report,
    render_portfolio_markdown,
    render_portfolio_text,
    resolve_positions,
    write_portfolio_reports,
)
from invest.redflags.thesis import create_thesis

try:
    from . import _builder_fixtures as fixtures
except ImportError:  # pragma: no cover - unittest discover from tests/redflags
    import _builder_fixtures as fixtures

try:
    from tests._helpers import run_cli
except ImportError:  # pragma: no cover - direct module execution
    from _helpers import run_cli  # type: ignore[no-redef]

AS_OF = "2026-03-31"

# Immutable analysis templates built once; _analysis_for deep-copies per call.
_RICH_TEMPLATE = fixtures.rich_analysis()
_MANIPULATED_TEMPLATE = fixtures.manipulated_analysis()


def _position(
    issuer_id,
    symbol,
    name,
    value,
    *,
    asset_class="equity",
    account="acct-a",
    instrument_type="STK",
    **extra,
):
    row = {
        "issuer_id": issuer_id,
        "symbol": symbol,
        "name": name,
        "asset_class": asset_class,
        "instrument_type": instrument_type,
        "market_value_base": value,
        "market_value_local": value,
        "account_id": account,
        "lot_id": f"{account}-{symbol}-{value}".replace(" ", "_"),
    }
    row.update(extra)
    return row


def _portfolio(positions, *, cash=0.0, cash_rows=None):
    invested = sum(float(position.get("market_value_base") or 0.0) for position in positions)
    document = {
        "schema_version": "portfolio-v1",
        "portfolio_id": "test-portfolio",
        "as_of": AS_OF,
        "base_currency": "EUR",
        "positions": positions,
        "totals": {
            "total_cash": cash,
            "invested_value": round(invested, 2),
            "total_net_assets": round(invested + cash, 2),
        },
    }
    if cash_rows:
        document["cash_positions"] = cash_rows
    return document


def _analysis_for(ticker, name, *, manipulated=False):
    analysis = copy.deepcopy(_MANIPULATED_TEMPLATE if manipulated else _RICH_TEMPLATE)
    analysis["ticker"] = ticker
    analysis["identity"] = dict(analysis.get("identity") or {})
    analysis["identity"].update({"ticker": ticker, "name": name})
    analysis["market"] = dict(analysis.get("market") or {})
    analysis["market"].update({"ticker": ticker, "company_name": name})
    inputs = analysis["financial_package"]["company_inputs"]
    inputs["ticker"] = ticker
    inputs["entity_name"] = name
    return analysis


def _write_fixture(directory, ticker, name, *, manipulated=False):
    path = Path(directory) / f"{ticker.casefold()}.json"
    path.write_text(json.dumps(_analysis_for(ticker, name, manipulated=manipulated)), encoding="utf-8")
    return path


def _empty_cache(directory):
    """Isolated empty analysis cache for builds.

    Without this, ``build_portfolio_report`` defaults to the developer's real
    ``.cache/invest/analyze`` and revalidates every ambient cached document on
    every build (~13s per build locally, and non-hermetic). The fixtures under
    ``analyses_dir`` are the intended inputs, so the cache must start empty.
    """
    cache = Path(directory) / "empty-cache"
    cache.mkdir(parents=True, exist_ok=True)
    return cache


class ResolvePositionsTests(unittest.TestCase):
    def test_dedup_same_issuer_across_accounts_and_listings(self):
        portfolio = _portfolio(
            [
                _position("ACME", "ACME", "Acme Inc", 100.0, account="acct-a"),
                _position("ACME", "ACME.US", "Acme Corporation", 50.0, account="acct-b"),
                _position(None, "ACME", "Acme Corp", 25.0, account="acct-c"),
                _position("SPY", "SPY", "SPDR S&P 500 ETF Trust", 200.0, asset_class="other", instrument_type="ETF"),
            ],
            cash=30.0,
        )
        resolved = resolve_positions(portfolio)
        acme = [row for row in resolved if row["issuer_id"] == "ACME"]
        self.assertEqual(len(acme), 1)
        self.assertTrue(acme[0]["research_eligible"])
        self.assertEqual(acme[0]["nav"], 175.0)
        self.assertEqual(acme[0]["position_count"], 3)
        self.assertEqual(acme[0]["account_count"], 3)
        fund = next(row for row in resolved if row["symbol"] == "SPY")
        self.assertFalse(fund["research_eligible"])
        cash = next(row for row in resolved if row["asset_class"] == "cash")
        self.assertFalse(cash["research_eligible"])
        self.assertEqual(round(sum(row["nav"] for row in resolved), 2), 405.0)

    def test_fund_named_like_company_is_not_merged_into_company(self):
        portfolio = _portfolio(
            [
                _position("GOOG", "GOOG", "Alphabet Inc Class C", 100.0),
                _position("FUND", "FUND", "Alphabet", 50.0, asset_class="other", instrument_type="ETF"),
            ]
        )
        resolved = resolve_positions(portfolio)
        company = next(row for row in resolved if row["issuer_id"] == "GOOG")
        fund = next(row for row in resolved if row["issuer_id"] == "FUND")
        self.assertTrue(company["research_eligible"])
        self.assertFalse(fund["research_eligible"])
        self.assertEqual(company["nav"], 100.0)
        self.assertEqual(fund["nav"], 50.0)
        self.assertEqual(len(resolved), 2)


class NavSeparationTests(unittest.TestCase):
    def test_research_eligible_nav_excludes_cash_funds_and_other(self):
        with TemporaryDirectory() as directory:
            analyses = Path(directory) / "analyses"
            analyses.mkdir()
            _write_fixture(analyses, "ACME", "Acme Inc")
            _write_fixture(analyses, "BETA", "Beta Corp")
            portfolio = _portfolio(
                [
                    _position("ACME", "ACME", "Acme Inc", 100.0),
                    _position("BETA", "BETA", "Beta Corp", 200.0),
                    _position("VUSA", "VUSA", "Vanguard S&P 500 UCITS ETF", 50.0, asset_class="other", instrument_type="ETF"),
                    _position("BTC", "BTC", "Bitcoin", 10.0, asset_class="crypto"),
                ],
                cash=40.0,
            )
            report = build_portfolio_report(portfolio, analyses_dir=analyses, cache=_empty_cache(directory), as_of=AS_OF, offline=True, skip_governance=True)
        self.assertEqual(report["total_nav"], 400.0)
        self.assertEqual(report["research_eligible_nav"], 300.0)
        self.assertEqual(report["non_research_eligible_nav"], 100.0)
        self.assertEqual(report["summary"]["total_nav"], 400.0)
        self.assertEqual(report["summary"]["research_eligible_nav"], 300.0)
        self.assertEqual(report["summary"]["non_research_eligible_nav"], 100.0)
        self.assertEqual(report["summary"]["unassessed"], [])

    def test_total_nav_retains_unallocated_balance_from_computed_total(self):
        with TemporaryDirectory() as directory:
            analyses = Path(directory) / "analyses"
            analyses.mkdir()
            _write_fixture(analyses, "ACME", "Acme Inc")
            portfolio = _portfolio([_position("ACME", "ACME", "Acme Inc", 100.0)], cash=30.0)
            portfolio["totals"]["total_net_assets"] = 150.0
            report = build_portfolio_report(portfolio, analyses_dir=analyses, cache=_empty_cache(directory), as_of=AS_OF, offline=True, skip_governance=True)
        self.assertEqual(report["total_nav"], 150.0)
        self.assertEqual(report["research_eligible_nav"], 100.0)
        self.assertEqual(report["non_research_eligible_nav"], 50.0)
        self.assertTrue(any("NAV reconciliation" in limitation for limitation in report["limitations"]))


class NavReconciliationTests(unittest.TestCase):
    def test_authoritative_total_never_replaced_by_larger_reconstruction(self):
        # Regression: a stale/enriched document whose position rows sum ABOVE the authoritative
        # accounting total must not silently lift total NAV to the reconstructed sum.
        with TemporaryDirectory() as directory:
            analyses = Path(directory) / "analyses"
            analyses.mkdir()
            _write_fixture(analyses, "ACME", "Acme Inc")
            portfolio = _portfolio([_position("ACME", "ACME", "Acme Inc", 200.0)], cash=0.0)
            # authoritative total is SMALLER than the reconstructed rows (stale/enriched case)
            portfolio["totals"]["total_net_assets"] = 150.0
            report = build_portfolio_report(portfolio, analyses_dir=analyses, cache=_empty_cache(directory), as_of=AS_OF, offline=True, skip_governance=True)
        self.assertEqual(report["total_nav"], 150.0)
        recon = report["nav_reconciliation"]
        self.assertEqual(recon["authoritative_source"], "portfolio_accounting_total_net_assets")
        self.assertEqual(recon["authoritative_nav"], 150.0)
        self.assertEqual(recon["reconstructed_positions_nav"], 200.0)
        self.assertEqual(recon["difference"], -50.0)
        self.assertTrue(recon["residual_or_unallocated"])
        self.assertTrue(any("NAV reconciliation" in limitation for limitation in report["limitations"]))

    def test_no_stated_total_uses_reconstructed(self):
        with TemporaryDirectory() as directory:
            analyses = Path(directory) / "analyses"
            analyses.mkdir()
            _write_fixture(analyses, "ACME", "Acme Inc")
            portfolio = _portfolio([_position("ACME", "ACME", "Acme Inc", 200.0)], cash=0.0)
            portfolio["totals"].pop("total_net_assets")
            report = build_portfolio_report(portfolio, analyses_dir=analyses, cache=_empty_cache(directory), as_of=AS_OF, offline=True, skip_governance=True)
        self.assertEqual(report["total_nav"], 200.0)
        self.assertEqual(report["nav_reconciliation"]["authoritative_source"], "reconstructed_positions")


class LegacyAnalysisFileTests(unittest.TestCase):
    def test_incompatible_and_malformed_analysis_files_are_unassessed_not_reused(self):
        # Re-homed from the deleted m7_5_2 coverage-docs module (which called the
        # private loader): the public contract is that an incompatible-schema or
        # malformed analysis file is not reused as if healthy.
        with TemporaryDirectory() as directory:
            analyses = Path(directory) / "analyses"
            analyses.mkdir()
            (analyses / "acme.json").write_text(
                json.dumps({"results": [{"mode": "full", "ticker": "ACME", "identity": {}, "market": {}, "financial_package": {}, "research": {}}]}),
                encoding="utf-8",
            )
            (analyses / "beta.json").write_text("{not json", encoding="utf-8")
            portfolio = _portfolio(
                [
                    _position("ACME", "ACME", "Acme Inc", 100.0),
                    _position("BETA", "BETA", "Beta Corp", 50.0),
                ]
            )
            report = build_portfolio_report(portfolio, analyses_dir=analyses, cache=_empty_cache(directory), as_of=AS_OF, offline=True, skip_governance=True)
        self.assertFalse(report["per_issuer"]["ACME"]["analysis_available"])
        self.assertFalse(report["per_issuer"]["BETA"]["analysis_available"])
        self.assertEqual({row["issuer_id"] for row in report["summary"]["unassessed"]}, {"ACME", "BETA"})


class BuildReportTests(unittest.TestCase):
    # One shared build for all tests in this class (previously each of the four
    # tests rebuilt the identical report). Each test deep-copies it in setUp so
    # no test can mutate another test's report.
    @classmethod
    def setUpClass(cls):
        cls._tmp = TemporaryDirectory()  # pylint: disable=attribute-defined-outside-init
        root = Path(cls._tmp.name)
        analyses = root / "analyses"
        analyses.mkdir()
        _write_fixture(analyses, "ACME", "Acme Inc")
        _write_fixture(analyses, "BETA", "Beta Corp", manipulated=True)
        _write_fixture(analyses, "GAMMA", "Gamma Holdings")
        thesis = root / "thesis.json"
        create_thesis(thesis, {"issuer_id": "BETA", "origin": "ai", "rationale": "Recurring revenue and pricing power support the thesis.", "as_of": "2025-06-30"})
        portfolio = _portfolio(
            [
                _position("ACME", "ACME", "Acme Inc", 1000.0),
                _position("BETA", "BETA", "Beta Corp", 500.0),
                _position("GAMMA", "GAMMA", "Gamma Holdings", 250.0),
                _position("MISSING", "MISSING", "Missing Company", 125.0),
                _position("SPY", "SPY", "SPDR S&P 500 ETF Trust", 200.0, asset_class="other", instrument_type="ETF"),
            ],
            cash=75.0,
        )
        cls._report = build_portfolio_report(
            portfolio,
            analyses_dir=analyses,
            cache=_empty_cache(root),
            thesis_store=thesis,
            as_of=AS_OF,
            offline=True,
            skip_governance=True,
            max_workers=2,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self.report = copy.deepcopy(self._report)

    def test_build_report_buckets_coverage_and_unassessed(self):
        report = self.report
        self.assertEqual(report["issuer_count"], 6)
        self.assertEqual(report["research_eligible_issuer_count"], 4)
        self.assertEqual(report["total_nav"], 2150.0)
        self.assertEqual(report["research_eligible_nav"], 1875.0)
        self.assertEqual(report["non_research_eligible_nav"], 275.0)
        summary = report["summary"]
        for key in (
            "highest_severity_findings",
            "newly_emerging",
            "worsening",
            "resolved",
            "invalidated_theses",
            "manual_review",
            "overlapping_causes",
            "affected_nav",
            "research_coverage",
            "category_coverage",
            "unassessed",
            "total_nav",
            "research_eligible_nav",
            "non_research_eligible_nav",
            "unassessed_nav",
        ):
            self.assertIn(key, summary)
        self.assertEqual(summary["affected_nav"], 500.0)
        self.assertEqual(summary["highest_severity"], "high")
        self.assertTrue(summary["newly_emerging"])
        self.assertTrue(summary["manual_review"])
        self.assertTrue(summary["category_coverage"])
        for row in summary["category_coverage"].values():
            self.assertEqual(row["nav"], 1875.0)
            self.assertIsNotNone(row["assessed_nav_fraction"])
        unassessed_ids = {row["issuer_id"] for row in summary["unassessed"]}
        self.assertIn("MISSING", unassessed_ids)
        self.assertEqual(summary["unassessed_nav"], 125.0)
        self.assertFalse(report["per_issuer"]["MISSING"]["analysis_available"])
        self.assertTrue(report["per_issuer"]["ACME"]["analysis_available"])

    def test_thesis_changes_present_when_store_has_entry(self):
        report = self.report
        rows = [row for row in report["thesis_changes"] if row["issuer_id"] == "BETA"]
        self.assertTrue(rows)
        self.assertEqual(rows[0]["original_as_of"], "2025-06-30")
        self.assertTrue(rows[0]["evolution"])
        self.assertIsInstance(rows[0]["material_changes"], list)

    def test_management_and_guidance_cover_each_issuer(self):
        report = self.report
        management_ids = {row["issuer_id"] for row in report["management"]["issuers"]}
        guidance_ids = {row["issuer_id"] for row in report["guidance_history"]["issuers"]}
        self.assertEqual(management_ids, {"ACME", "BETA", "GAMMA", "MISSING"})
        self.assertEqual(guidance_ids, {"ACME", "BETA", "GAMMA", "MISSING"})
        self.assertIn("finding_count", report["management"])
        self.assertIn("hit_rate", report["guidance_history"])
        public = public_report(report)
        for view in ("red-flags", "thesis-changes", "management", "guidance-history"):
            self.assertIn("Portfolio red flags", render_portfolio_text(report, view=view))
            self.assertIn("Portfolio red flags", render_portfolio_text(public, view=view))

    def test_public_report_removes_portfolio_amounts(self):
        report = self.report
        public = public_report(report)
        self.assertNotIn("total_nav", public)
        self.assertNotIn("nav", public["per_issuer"]["ACME"])
        self.assertNotIn("nav", public["summary"]["highest_severity_findings"][0])
        markdown = render_portfolio_markdown(public)
        self.assertNotIn("Affected research-eligible NAV: **5", markdown)


class WriteReportsTests(unittest.TestCase):
    def test_write_reports_writes_md_json_xlsx_under_out_dir(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            analyses = root / "analyses"
            analyses.mkdir()
            _write_fixture(analyses, "ACME", "Acme Inc")
            portfolio = _portfolio([_position("ACME", "ACME", "Acme Inc", 100.0)])
            report = build_portfolio_report(portfolio, analyses_dir=analyses, cache=_empty_cache(directory), as_of=AS_OF, offline=True, skip_governance=True)
            out = root / "private"
            paths = write_portfolio_reports(report, out_dir=out)
            self.assertEqual(set(paths), {"md", "json", "xlsx"})
            for path in paths.values():
                target = Path(path)
                self.assertTrue(target.is_file())
                self.assertGreater(target.stat().st_size, 0)
            self.assertTrue(zipfile.is_zipfile(paths["xlsx"]))
            with zipfile.ZipFile(paths["xlsx"]) as archive:
                self.assertIn("xl/workbook.xml", archive.namelist())
            payload = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
            self.assertEqual(payload["total_nav"], 100.0)
            self.assertIn("Portfolio red flags", Path(paths["md"]).read_text(encoding="utf-8"))


class CliTests(unittest.TestCase):
    def test_portfolio_red_flags_cli_replay(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            analyses = root / "analyses"
            analyses.mkdir()
            _write_fixture(analyses, "ACME", "Acme Inc")
            portfolio = _portfolio(
                [
                    _position("ACME", "ACME", "Acme Inc", 100.0),
                    _position("MISSING", "MISSING", "Missing Company", 25.0),
                ],
                cash=10.0,
            )
            portfolio_path = root / "computed.json"
            portfolio_path.write_text(json.dumps(portfolio), encoding="utf-8")
            empty_cache = _empty_cache(directory)
            out_dir = root / "private"
            json_out = root / "explicit.json"
            result = run_cli(
                [
                    "portfolio",
                    "red-flags",
                    "--portfolio",
                    str(portfolio_path),
                    "--analyses-dir",
                    str(analyses),
                    "--cache-dir",
                    str(empty_cache),
                    "--thesis-file",
                    str(root / "thesis.json"),
                    "--as-of",
                    AS_OF,
                    "--offline",
                    "--no-governance",
                    "--out-dir",
                    str(out_dir),
                    "--format",
                    "json",
                    "--json",
                    str(json_out),
                    "--max-workers",
                    "2",
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json_out.is_file())
            payload = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertEqual(payload["total_nav"], 135.0)
            self.assertEqual(payload["research_eligible_nav"], 125.0)
            self.assertEqual(payload["portfolio_id"], "test-portfolio")
            for name in ("portfolio-red-flags.md", "portfolio-red-flags.json", "portfolio-red-flags.xlsx"):
                self.assertTrue((out_dir / name).is_file(), name)
            self.assertNotIn('"total_nav"', result.stdout)


if __name__ == "__main__":
    unittest.main()
