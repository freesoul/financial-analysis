"""Offline end-to-end tests for the Milestone 7.6 briefing orchestrator.

Uses a hand-solvable isolated mini-portfolio and synthetic company analysis in temporary
directories. No shared caches, network or AI calls are touched.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from invest.briefing.orchestrator import run_briefing
from invest.briefing.render import public_report, render_executive_markdown, render_executive_text, render_report_json
from invest.briefing.state import BriefingStateStore
from invest.briefing.watchlist import save_watchlist
from invest.cli import main as cli_main
from invest.dev.stages import STAGE_RUNNERS
from invest.portfolio.accounting import new_portfolio
from tests.briefing.test_company import make_analysis


def _portfolio(price: float = 137.42, cash: float = 2345.67) -> dict:
    """Minimal hand-solvable canonical portfolio: 10 MSFT shares at ``price`` + EUR cash."""
    portfolio = new_portfolio(base_currency="EUR", portfolio_id="default")
    portfolio["updated_at"] = "2026-12-26T08:00:00Z"
    portfolio["accounts"] = {"ACC1": {"account_id": "ACC1", "broker": "ibkr", "name": "Main", "base_currency": "EUR"}}
    portfolio["issuers"] = {"issuer_msft": {"issuer_id": "issuer_msft", "name": "Microsoft Corp", "sector": "Technology", "country": "US"}}
    portfolio["instruments"] = {
        "inst_msft": {
            "instrument_id": "inst_msft",
            "issuer_id": "issuer_msft",
            "symbol": "MSFT",
            "name": "Microsoft",
            "asset_class": "equity",
            "isin": "US5949181045",
            "currency": "EUR",
        }
    }
    portfolio["listings"] = {"listing_msft": {"listing_id": "listing_msft", "ticker": "MSFT", "exchange": "XETRA", "currency": "EUR"}}
    portfolio["lots"] = [
        {
            "lot_id": "lot1",
            "account_id": "ACC1",
            "instrument_id": "inst_msft",
            "listing_id": "listing_msft",
            "issuer_id": "issuer_msft",
            "quantity": 10.0,
            "market_price": price,
            "currency": "EUR",
            "cost_basis": 800.0,
        }
    ]
    portfolio["cash_positions"] = [{"cash_id": "cash1", "account_id": "ACC1", "currency": "EUR", "settled_amount": cash, "unsettled_amount": 0.0, "unclassified_amount": 0.0}]
    portfolio["imports"] = [{"import_id": "imp1", "broker": "ibkr", "statement_date": "2026-12-26", "source_sha256": "abc123", "import_mode": "snapshot"}]
    return portfolio


class BriefingOrchestratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.analyses = self.root / "analyses"
        self.analyses.mkdir()
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.state_dir = self.root / "state"
        self.out_dir = self.root / "out"
        self.portfolio_path = self.root / "portfolio.json"
        self.portfolio_path.write_text(json.dumps(_portfolio()), encoding="utf-8")
        self.conditions_path = self.root / "conditions.json"
        self.conditions_path.write_text(
            json.dumps(
                {
                    "status": "ok",
                    "as_of": "2026-12-26",
                    "regional_conditions": {},
                    "sector_conditions": {},
                }
            ),
            encoding="utf-8",
        )
        self.events_path = self.root / "events.json"
        self.events_path.write_text('{"events": []}', encoding="utf-8")
        self.market_data_path = self.root / "market_data.json"
        self.market_data_path.write_text(
            json.dumps(
                {
                    "as_of": "2026-12-26",
                    "source": "synthetic_market_data",
                    "base_currency": "EUR",
                    "prices": {"MSFT": [{"date": "2026-12-26", "close": 100.0, "currency": "EUR"}]},
                    "fx": {},
                }
            ),
            encoding="utf-8",
        )
        self.thesis_path = self.root / "thesis.json"
        self.write_analysis(make_analysis(ticker="MSFT", as_of="2026-12-20", price=100.0, base_value=120.0, publishable=True))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_analysis(self, analysis: dict, ticker: str = "MSFT") -> None:
        (self.analyses / f"{ticker}.json").write_text(json.dumps(analysis), encoding="utf-8")

    def run_case(self, **overrides) -> dict:
        kwargs = {
            "as_of": "2026-12-27T08:00:00+01:00",
            "offline": True,
            "brokers": [],
            "portfolio_path": str(self.portfolio_path),
            "analyses_dir": str(self.analyses),
            "cache_dir": str(self.cache),
            "conditions_path": str(self.conditions_path),
            "events_path": str(self.events_path),
            "market_data_path": str(self.market_data_path),
            "thesis_file": str(self.thesis_path),
            "state_dir": str(self.state_dir),
            "out_dir": str(self.out_dir),
            "save_outputs": True,
        }
        kwargs.update(overrides)
        return run_briefing(**kwargs)

    def test_first_briefing_establishes_baseline_without_false_new_claims(self) -> None:
        report = self.run_case()
        self.assertEqual(report["status"], "complete")
        self.assertTrue(report["baseline"]["is_baseline"])
        self.assertEqual(report["developments"], [])
        self.assertEqual(report["metrics"]["material_changes_detected"], 0)
        self.assertTrue(report["state"]["committed"])
        self.assertNotEqual(report["quality"].get("overall"), "fail", report["quality"].get("failed_checks"))
        # Sanitized terminal/markdown output never exposes absolute portfolio amounts.
        executive = render_executive_text(report)
        markdown = render_executive_markdown(report)
        public_json = render_report_json(report, public=True)
        self.assertIn("first briefing", executive.lower())
        for text in (executive, markdown, public_json):
            self.assertNotIn("2,345.67", text)
            self.assertNotIn("1,374.20", text)
            self.assertNotIn("3,719.87", text)
            self.assertNotIn("2345.67", text)
            self.assertNotIn("3719.87", text)
        self.assertTrue(Path(report["state"]["outputs"]["latest_json"]).is_file())
        self.assertTrue(Path(report["state"]["outputs"]["latest_executive"]).is_file())
        self.assertTrue(Path(report["state"]["outputs"]["latest_executive_html"]).is_file())
        self.assertEqual(public_report(report)["privacy"]["public_sanitized"], True)

    def test_identical_repeated_briefing_is_incremental_and_silent(self) -> None:
        first = self.run_case()
        second = self.run_case()
        self.assertFalse(second["baseline"]["is_baseline"])
        self.assertEqual(second["baseline"]["previous_briefing_id"], first["briefing_id"])
        self.assertEqual(second["developments"], [])
        self.assertTrue(second["quiet_day"])
        self.assertEqual(second["metrics"]["ai_calls"], 0)
        self.assertEqual(second["metrics"]["estimated_cost_eur"], 0.0)
        self.assertEqual(second["metrics"]["provider_requests"], 0)
        self.assertEqual(second["metrics"]["companies_reused"], 1)
        self.assertGreaterEqual(second["incremental"]["avoided_work"]["company_research_reports_reused"], 1)
        self.assertIn("unchanged", {row.get("kind") for row in second["incremental"]["changes"]})
        third = self.run_case()
        self.assertEqual(third["content_fingerprint"], second["content_fingerprint"])
        self.assertEqual(third["briefing_id"], second["briefing_id"])
        self.assertEqual(third["developments"], [])
        # State history keeps one entry per identical briefing identity.
        entries = json.loads((self.state_dir / "state" / "history.json").read_text(encoding="utf-8"))["entries"]
        self.assertEqual(len([row for row in entries if row.get("committed")]), 2)

    def test_new_financial_results_and_guidance_revision_are_detected_with_consequences(self) -> None:
        self.run_case()
        revised_guidance = [{"metric": "revenue", "period": "FY2027", "guidance_low": 900.0, "guidance_high": 1000.0, "status": "active"}]
        self.write_analysis(
            make_analysis(
                ticker="MSFT",
                as_of="2026-12-26",
                price=100.0,
                base_value=95.0,
                period_end="2026-12-31",
                revenue=700.0,
                operating_income=100.0,
                guidance_rows=revised_guidance,
                publishable=True,
            )
        )
        second = self.run_case()
        self.assertTrue(second["state"]["committed"])
        categories = {(row.get("category"), row.get("subcategory")) for row in second["developments"]}
        self.assertIn(("financial_results", "new_financial_results"), categories)
        self.assertTrue(any(row.get("category") == "guidance" for row in second["developments"]))
        results_row = next(row for row in second["developments"] if row.get("category") == "financial_results")
        for field in (
            "what_happened",
            "available_at",
            "source",
            "previous_expectation",
            "what_changed",
            "financial_significance",
            "thesis_implication",
            "confidence",
            "uncertainty",
            "monitor_next",
        ):
            self.assertIn(field, results_row)
        self.assertTrue(results_row["monitor_next"])
        self.assertIn(results_row["priority"], {"critical", "high", "medium"})
        # Downstream valuation comparison and selective recomputation reflect the changed issuer only.
        self.assertTrue(second["valuation_attribution"])
        comparison = second["valuation_attribution"][0]
        self.assertEqual(comparison["previous"]["base_value_per_share"], 120.0)
        self.assertEqual(comparison["current"]["base_value_per_share"], 95.0)
        self.assertTrue(any(change.get("kind") == "company_evidence" and "issuer_msft" in (change.get("issuer_ids") or []) for change in second["incremental"]["changes"]))
        self.assertIn("company_research", {row for row in second["incremental"]["components_recomputed"]} | {row for row in second["incremental"]["components_reused"]})
        # A newly published financial period is a material change, not a manufactured quiet day.
        self.assertFalse(second["quiet_day"])
        self.assertEqual(second["metrics"]["material_changes_detected"], len(second["developments"]))

    def test_failed_briefing_preserves_previous_authoritative_state(self) -> None:
        baseline = self.run_case()
        failed = self.run_case(portfolio_path=str(self.root / "missing-portfolio.json"))
        self.assertEqual(failed["status"], "partial")
        self.assertFalse(failed["state"]["committed"])
        self.assertTrue(any("portfolio snapshot unavailable" in row for row in failed["limitations"]))
        store = BriefingStateStore(self.state_dir)
        latest = store.load_latest()
        self.assertEqual(latest["briefing_id"], baseline["briefing_id"])
        committed = [row for row in json.loads((self.state_dir / "state" / "history.json").read_text(encoding="utf-8"))["entries"] if row.get("committed")]
        self.assertEqual(len(committed), 1)
        # A subsequent successful run still compares against the preserved baseline.
        recovered = self.run_case()
        self.assertEqual(recovered["baseline"]["previous_briefing_id"], baseline["briefing_id"])

    def test_plan_only_and_dry_run_do_not_advance_baseline(self) -> None:
        baseline = self.run_case()
        self.write_analysis(make_analysis(ticker="MSFT", as_of="2026-12-26", price=100.0, base_value=90.0, period_end="2026-12-31", revenue=650.0, operating_income=90.0, publishable=True))
        preview = self.run_case(plan_only=True)
        self.assertFalse(preview["state"]["committed"])
        self.assertEqual(BriefingStateStore(self.state_dir).load_latest()["briefing_id"], baseline["briefing_id"])
        dry = self.run_case(dry_run=True)
        self.assertFalse(dry["state"]["committed"])
        self.assertEqual(BriefingStateStore(self.state_dir).load_latest()["briefing_id"], baseline["briefing_id"])
        real = self.run_case()
        self.assertTrue(real["state"]["committed"])
        self.assertNotEqual(real["briefing_id"], baseline["briefing_id"])

    def test_historical_cutoff_never_uses_future_briefing_state(self) -> None:
        baseline = self.run_case()
        historical = self.run_case(as_of="2026-12-20T08:00:00+01:00")
        self.assertTrue(historical["baseline"]["is_baseline"])
        self.assertIsNone(historical["baseline"]["previous_briefing_id"])
        self.assertNotEqual(historical["briefing_id"], baseline["briefing_id"])
        # Historical/preview run does not replace the live authoritative baseline.
        self.assertEqual(BriefingStateStore(self.state_dir).load_latest()["briefing_id"], baseline["briefing_id"])

    def test_watchlist_change_without_portfolio_change_is_isolated(self) -> None:
        watchlist_path = self.root / "watchlist.json"
        save_watchlist([{"ticker": "MSFT"}], watchlist_path)
        baseline = self.run_case(include_watchlist=True, watchlist_path=str(watchlist_path))
        self.write_analysis(make_analysis(ticker="NVDA", as_of="2026-12-20", price=100.0, base_value=130.0, publishable=True), ticker="NVDA")
        save_watchlist([{"ticker": "MSFT"}, {"ticker": "NVDA"}], watchlist_path)
        changed = self.run_case(include_watchlist=True, watchlist_path=str(watchlist_path))
        self.assertEqual(changed["portfolio"]["changes"], [])
        self.assertTrue(any(row.get("watchlist") for row in changed["portfolio"]["positions"]))
        self.assertEqual(changed["state"]["committed"], True)
        self.assertNotEqual(changed["content_fingerprint"], baseline["content_fingerprint"])
        # Portfolio snapshot identity did not change merely because the watchlist changed.
        self.assertEqual(changed["portfolio"]["snapshot_identity"], baseline["portfolio"]["snapshot_identity"])

    def test_offline_ai_budget_is_refused_without_expenditure(self) -> None:
        report = self.run_case(budget_eur=0.25)
        self.assertFalse(report["mode"]["ai_enabled"])
        self.assertEqual(report["metrics"]["ai_calls"], 0)
        self.assertEqual(report["metrics"]["estimated_cost_eur"], 0.0)
        self.assertTrue(any("AI" in row and "offline" in row for row in report["limitations"]))
        with self.assertRaises(ValueError):
            self.run_case(budget_eur=5.0)

    def test_changes_only_filters_to_material_new_developments(self) -> None:
        baseline = self.run_case()
        self.write_analysis(make_analysis(ticker="MSFT", as_of="2026-12-26", price=100.0, base_value=90.0, period_end="2026-12-31", revenue=650.0, operating_income=90.0, publishable=True))
        changed = self.run_case(changes_only=True)
        self.assertTrue(changed["mode"]["changes_only"])
        self.assertTrue(changed["developments"])
        self.assertTrue(all(row.get("priority") in {"critical", "high", "medium"} for row in changed["developments"]))
        self.assertNotEqual(changed["briefing_id"], baseline["briefing_id"])

    def test_production_cli_and_component_stage_parity(self) -> None:
        cli_state = self.root / "cli_state"
        cli_out = self.root / "cli_out"
        args = [
            "briefing",
            "--offline",
            "--as-of",
            "2026-12-27T08:00:00+01:00",
            "--portfolio",
            str(self.portfolio_path),
            "--brokers",
            "",
            "--analyses-dir",
            str(self.analyses),
            "--cache-dir",
            str(self.cache),
            "--conditions-file",
            str(self.conditions_path),
            "--events-file",
            str(self.events_path),
            "--market-data",
            str(self.market_data_path),
            "--thesis-file",
            str(self.thesis_path),
            "--state-dir",
            str(cli_state),
            "--out-dir",
            str(cli_out),
            "--format",
            "text",
        ]
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            code = cli_main(args)
        self.assertEqual(code, 0)
        self.assertIn("DAILY INVESTMENT BRIEFING", stdout.getvalue())
        self.assertIn("HTML briefing:", stderr.getvalue())
        self.assertTrue((cli_out / "latest_executive.html").is_file())
        component_state = self.root / "component_state"
        component_out = self.root / "component_out"
        stage_output = STAGE_RUNNERS["briefing_run"](
            {
                "as_of": "2026-12-27T08:00:00+01:00",
                "portfolio_path": str(self.portfolio_path),
                "brokers": [],
                "analyses_dir": str(self.analyses),
                "cache_dir": str(self.cache),
                "conditions_path": str(self.conditions_path),
                "events_path": str(self.events_path),
                "market_data_path": str(self.market_data_path),
                "thesis_file": str(self.thesis_path),
                "state_dir": str(component_state),
                "out_dir": str(component_out),
                "save_outputs": True,
            }
        )
        self.assertEqual(stage_output["outputs"]["status"], "complete")
        cli_report = json.loads((cli_out / "latest.json").read_text(encoding="utf-8"))
        component_report = json.loads((component_out / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(cli_report["content_fingerprint"], component_report["content_fingerprint"])
        self.assertEqual(cli_report["briefing_id"], component_report["briefing_id"])
        self.assertEqual(cli_report["developments"], component_report["developments"])
        self.assertEqual(cli_report["quality"].get("overall"), component_report["quality"].get("overall"))
        self.assertEqual(component_report["metrics"]["ai_calls"], 0)

    def test_no_save_does_not_advance_state(self) -> None:
        baseline = self.run_case()
        self.write_analysis(make_analysis(ticker="MSFT", as_of="2026-12-26", price=100.0, base_value=90.0, period_end="2026-12-31", revenue=650.0, operating_income=90.0, publishable=True))
        preview = self.run_case(save_outputs=False)
        self.assertFalse(preview["state"]["persisted"])
        self.assertFalse(preview["state"]["committed"])
        self.assertEqual(BriefingStateStore(self.state_dir).load_latest()["briefing_id"], baseline["briefing_id"])
        committed = self.run_case()
        self.assertTrue(committed["state"]["committed"])
        self.assertNotEqual(committed["briefing_id"], baseline["briefing_id"])

    def test_plan_only_preview_skips_refresh_and_ai(self) -> None:
        baseline = self.run_case()
        called: list[int] = []
        preview = self.run_case(
            as_of="2026-12-27T09:00:00+01:00",
            offline=False,
            refresh=True,
            plan_only=True,
            budget_eur=0.25,
            refresh_fn=lambda: called.append(1),
        )
        self.assertEqual(called, [])
        self.assertFalse(preview["mode"]["refresh"])
        self.assertFalse(preview["mode"]["ai_enabled"])
        self.assertEqual(preview["metrics"]["ai_calls"], 0)
        self.assertEqual(preview["metrics"]["estimated_cost_eur"], 0.0)
        self.assertTrue(any("AI budget was not used" in row for row in preview["limitations"]))
        self.assertFalse(preview["state"]["committed"])
        self.assertEqual(BriefingStateStore(self.state_dir).load_latest()["briefing_id"], baseline["briefing_id"])

    def test_public_report_strips_production_amount_keys(self) -> None:
        report = self.run_case()
        public = public_report(report)
        public_json = json.dumps(public)
        for key in ("current_nav", "previous_nav", "unexplained_residual", "accounting_total_nav"):
            self.assertNotIn(f'"{key}"', public_json)
        self.assertNotIn('"lot1"', public_json)
        self.assertNotIn('"ACC1"', public_json)
        self.assertNotIn("loss_base", public_json)
        for amount in ("2,345.67", "3,719.87", "2345.67", "3719.87"):
            self.assertNotIn(amount, public_json)

    def test_uncommitted_same_id_does_not_evict_committed_state(self) -> None:
        baseline = self.run_case()
        store = BriefingStateStore(self.state_dir)
        audit = store.persist(baseline, authoritative=False, partial=True)
        self.assertTrue(audit["persisted"])
        self.assertFalse(audit["committed"])
        latest = store.load_latest()
        self.assertEqual(latest["briefing_id"], baseline["briefing_id"])
        previous = store.load_previous(as_of="2026-12-27T08:00:00+01:00")
        self.assertEqual(previous["briefing_id"], baseline["briefing_id"])
        entries = json.loads((self.state_dir / "state" / "history.json").read_text(encoding="utf-8"))["entries"]
        self.assertTrue(any(row.get("briefing_id") == baseline["briefing_id"] and row.get("committed") for row in entries))

    def test_multiple_distinct_red_flags_same_issuer_are_not_merged(self) -> None:
        self.run_case()
        analysis = make_analysis(ticker="MSFT", as_of="2026-12-26", price=100.0, base_value=120.0, publishable=True)
        analysis["red_flags"] = [
            {"finding_id": "RF-1", "category": "litigation", "rule_id": "R1", "status": "active", "severity": "high", "statement": "Material litigation disclosed", "evidence_ids": ["E1"]},
            {"finding_id": "RF-2", "category": "accounting", "rule_id": "R2", "status": "active", "severity": "high", "statement": "Internal control weakness disclosed", "evidence_ids": ["E2"]},
        ]
        self.write_analysis(analysis)
        report = self.run_case()
        red_flags = [row for row in report["developments"] if row.get("category") == "red_flags"]
        self.assertEqual(len(red_flags), 2, [row.get("title") for row in red_flags])
        self.assertEqual(len({row["development_id"] for row in red_flags}), 2)


if __name__ == "__main__":
    unittest.main()
