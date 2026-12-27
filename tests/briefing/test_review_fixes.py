"""Regression tests for the post-implementation code review findings (Milestone 7.6)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from invest.briefing import environment as environment_module
from invest.briefing import orchestrator as orchestrator_module
from invest.briefing.changes import deduplicate_developments, development_content_signature, group_shared_developments
from invest.briefing.company import build_company_state_payload, build_research_inventory, compare_valuations
from invest.briefing.environment import build_environment
from invest.briefing.inputs import _latest_cached_conditions
from invest.briefing.market_data_cache import load_briefing_market_data
from invest.briefing.orchestrator import run_briefing
from invest.briefing.portfolio_intel import identify_opportunities
from invest.briefing.privacy import redact_identifiers
from invest.briefing.quality import quality_summary
from invest.briefing.render import public_report, render_executive_text
from invest.briefing.snapshot import load_portfolio_snapshot, snapshot_metadata
from invest.briefing.state import BriefingStateStore
from invest.dev.stages import STAGE_RUNNERS
from tests.briefing.test_company import make_analysis
from tests.briefing.test_orchestrator import _portfolio
from tests.briefing.test_render import rich_report
from tests.briefing.test_snapshot import _raw_portfolio
from tests.validation.m7_6_briefing_validation import validate_briefing_report


def _analysis_file(tmp: Path, ticker: str = "MSFT", **kwargs) -> Path:
    analyses = tmp / "analyses"
    analyses.mkdir(exist_ok=True)
    path = analyses / f"{ticker}.json"
    path.write_text(json.dumps(make_analysis(ticker=ticker, **kwargs)), encoding="utf-8")
    return path


def _briefing_kwargs(tmp: Path, **overrides) -> dict:
    analyses = tmp / "analyses"
    analyses.mkdir(exist_ok=True)
    cache = tmp / "cache"
    cache.mkdir(exist_ok=True)
    portfolio = tmp / "portfolio.json"
    if not portfolio.exists():
        portfolio.write_text(json.dumps(_portfolio()), encoding="utf-8")
    conditions = tmp / "conditions.json"
    if not conditions.exists():
        conditions.write_text('{"status":"ok","as_of":"2026-12-26","regional_conditions":{},"sector_conditions":{}}', encoding="utf-8")
    events = tmp / "events.json"
    if not events.exists():
        events.write_text('{"events":[]}', encoding="utf-8")
    market = tmp / "market.json"
    if not market.exists():
        market.write_text(
            json.dumps({"as_of": "2026-12-26", "source": "synthetic", "base_currency": "EUR", "prices": {"MSFT": [{"date": "2026-12-26", "close": 100.0, "currency": "EUR"}]}, "fx": {}}),
            encoding="utf-8",
        )
    if not (analyses / "MSFT.json").exists():
        _analysis_file(tmp, ticker="MSFT", as_of="2026-12-20", price=100.0, base_value=120.0, publishable=True)
    kwargs = {
        "as_of": "2026-12-27T08:00:00+01:00",
        "offline": True,
        "brokers": [],
        "portfolio_path": str(portfolio),
        "analyses_dir": str(analyses),
        "cache_dir": str(cache),
        "conditions_path": str(conditions),
        "events_path": str(events),
        "market_data_path": str(market),
        "thesis_file": str(tmp / "thesis.json"),
        "state_dir": str(tmp / "state"),
        "out_dir": str(tmp / "out"),
        "save_outputs": True,
        **overrides,
    }
    return kwargs


class SnapshotReviewFixTests(unittest.TestCase):
    def test_refresh_dispatches_sync_with_selected_broker_and_currency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "portfolio.json"
            path.write_text(json.dumps(_raw_portfolio()), encoding="utf-8")
            captured = {}

            def fake_single(args, broker, active_store, env_map):
                captured.update({"command": args.brokers_command, "broker": broker, "all": args.all_brokers, "currency": args.base_currency})
                return {"status": "ok"}

            with mock.patch("invest.brokers.cli._run_single_broker", side_effect=fake_single):
                snapshot = load_portfolio_snapshot(
                    brokers=["etoro"],
                    portfolio_path=str(path),
                    offline=False,
                    refresh=True,
                    base_currency="USD",
                    as_of="2026-12-27",
                )
            self.assertEqual(captured, {"command": "sync", "broker": "etoro", "all": False, "currency": "USD"})
            self.assertEqual(snapshot["refresh_status"], "ok")
            self.assertEqual(snapshot["refresh_attempts"], 1)
            self.assertEqual(snapshot["provider_requests"], 1)

    def test_snapshot_postdating_analytical_cutoff_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = _raw_portfolio()
            raw["updated_at"] = "2026-12-27T08:00:00Z"
            raw["imports"] = [{"import_id": "future", "broker": "ibkr", "statement_date": "2026-12-27", "source_sha256": "abc"}]
            path = root / "portfolio.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            snapshot = load_portfolio_snapshot(portfolio_path=str(path), offline=True, as_of="2026-12-20T08:00:00Z")
            self.assertEqual(snapshot["status"], "unavailable")
            self.assertTrue(any("snapshot_postdates_as_of" in reason for reason in snapshot.get("reasons") or []))

    def test_mixed_age_broker_snapshots_do_not_mask_stale_broker(self) -> None:
        raw = {
            "imports": [
                {"import_id": "1", "broker": "ibkr", "statement_date": "2026-12-27", "source_sha256": "a"},
                {"import_id": "2", "broker": "etoro", "statement_date": "2026-12-18", "source_sha256": "b"},
            ],
            "lots": [],
        }
        warnings: list[str] = []
        meta = snapshot_metadata(raw, {}, as_of="2026-12-27", warnings=warnings)
        self.assertTrue(meta["stale"])
        self.assertTrue(meta["mixed_age"])
        self.assertEqual(meta["snapshot_as_of"], "2026-12-18")
        self.assertTrue(any("mixed-age" in warning for warning in warnings))


class ConditionsCutoffReviewFixTests(unittest.TestCase):
    def test_conditions_report_postdating_cutoff_is_refused(self) -> None:
        report = {
            "as_of": "2026-12-27T08:00:00Z",
            "status": "ok",
            "source": "synthetic",
            "regional_conditions": {"us": {"macro": {"headline_cpi_yoy": {"value": 3.0, "date": "2026-12-01", "previous_value": 2.9, "previous_date": "2026-11-01"}}}},
            "sector_conditions": {},
        }
        env = build_environment(conditions_report=report, as_of="2026-12-20T08:00:00Z", offline=True)
        self.assertEqual(env["status"], "unavailable")
        self.assertTrue(env["freshness"]["report_postdates_cutoff"])
        self.assertTrue(any("postdates analytical cutoff" in item for item in env["missing_evidence"]))

    def test_indicator_observation_after_cutoff_is_unavailable(self) -> None:
        report = {
            "as_of": "2026-12-20T08:00:00Z",
            "status": "ok",
            "source": "synthetic",
            "regional_conditions": {"us": {"macro": {"headline_cpi_yoy": {"value": 3.0, "date": "2026-12-26", "previous_value": 2.9, "previous_date": "2026-11-01"}}}},
            "sector_conditions": {},
        }
        env = build_environment(conditions_report=report, as_of="2026-12-20T08:00:00Z", offline=True)
        indicators = env["regions"]["us"]["indicators"]
        cpi = next(row for row in indicators if row["indicator_id"].endswith("headline_cpi_yoy"))
        self.assertEqual(cpi["status"], "unavailable")
        self.assertIsNone(cpi["value"])
        self.assertTrue(any("after analytical cutoff" in item for item in cpi.get("missing_evidence") or []))

    def test_explicit_cached_conditions_postdating_cutoff_is_not_selected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conditions.json"
            path.write_text(json.dumps({"as_of": "2026-12-27T08:00:00Z"}), encoding="utf-8")
            self.assertIsNone(_latest_cached_conditions(str(path), as_of="2026-12-20T08:00:00Z"))
            self.assertEqual(_latest_cached_conditions(str(path), as_of="2026-12-27T09:00:00Z"), path)


class ChangesReviewFixTests(unittest.TestCase):
    def test_conflicting_explicit_event_ids_are_not_grouped_by_similarity(self) -> None:
        rows = [
            {
                "development_id": "D1",
                "event_id": "EVT_A",
                "category": "export_control",
                "title": "Export restriction expands for advanced equipment",
                "what_happened": "Restriction A enacted",
                "issuer_id": "A",
                "ticker": "A",
                "priority": "high",
            },
            {
                "development_id": "D2",
                "event_id": "EVT_B",
                "category": "export_control",
                "title": "Export restriction expands for advanced equipment",
                "what_happened": "Restriction B enacted",
                "issuer_id": "B",
                "ticker": "B",
                "priority": "high",
            },
        ]
        grouped = group_shared_developments(rows)
        self.assertEqual(len(grouped), 2)

    def test_successive_material_revisions_with_same_status_are_not_unchanged(self) -> None:
        previous = {
            "development_id": "DEV_1",
            "event_id": "EVT_MACRO",
            "category": "environment",
            "title": "Brent crude oil revised",
            "what_happened": "Brent crude oil revised: 80 -> 90",
            "what_changed": "80 -> 90",
            "status": "revised",
            "underlying_status": "revised",
            "available_at": "2026-12-26",
            "payload": {"underlying_status": "revised"},
        }
        previous["content_signature"] = development_content_signature(previous)
        current = {
            "development_id": "DEV_1",
            "event_id": "EVT_MACRO",
            "category": "environment",
            "title": "Brent crude oil revised",
            "what_happened": "Brent crude oil revised: 90 -> 105",
            "what_changed": "90 -> 105",
            "status": "revised",
            "underlying_status": "revised",
            "available_at": "2026-12-27",
            "payload": {"underlying_status": "revised"},
        }
        deduped, _ = deduplicate_developments([current], previous_state={"significant_events": [previous]})
        self.assertEqual(deduped[0]["status"], "revised")

    def test_identical_repeated_revision_remains_persistent(self) -> None:
        row = {
            "development_id": "DEV_1",
            "event_id": "EVT_MACRO",
            "category": "environment",
            "title": "Brent crude oil revised",
            "what_happened": "Brent crude oil revised: 80 -> 90",
            "what_changed": "80 -> 90",
            "status": "revised",
            "underlying_status": "revised",
            "available_at": "2026-12-26",
            "payload": {"underlying_status": "revised"},
        }
        row["content_signature"] = development_content_signature(row)
        deduped, _ = deduplicate_developments([dict(row)], previous_state={"significant_events": [row]})
        self.assertEqual(deduped[0]["status"], "persistent")


class StatePrecisionReviewFixTests(unittest.TestCase):
    def test_intraday_since_does_not_select_later_same_day_briefing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = BriefingStateStore(Path(tmp) / "state")

            def report(briefing_id: str, as_of: str) -> dict:
                return {"briefing_id": briefing_id, "as_of": as_of, "information_cutoff": as_of, "content_fingerprint": briefing_id, "generated_at_utc": as_of, "state_payload": {}, "portfolio": {}}

            store.persist(report("BRF_0900", "2026-12-27T09:00:00Z"), authoritative=True)
            store.persist(report("BRF_1600", "2026-12-27T16:00:00Z"), authoritative=True)
            selected = store.load_previous(as_of="2026-12-27T20:00:00Z", since="2026-12-27T10:00:00Z")
            self.assertEqual(selected["briefing_id"], "BRF_0900")


class MarketCacheReviewFixTests(unittest.TestCase):
    def test_historical_cutoff_before_compact_window_returns_full_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "market.json"
            rows = [{"date": f"2026-12-{day:02d}", "close": float(day), "currency": "USD"} for day in range(20, 27)]
            source.write_text(
                json.dumps({"as_of": "2026-12-26", "source": "synthetic", "base_currency": "EUR", "prices": {"X": rows}, "fx": {}}),
                encoding="utf-8",
            )
            compact = load_briefing_market_data(source, cache_dir=root / "cache", as_of="2026-12-27", max_points=2)
            self.assertEqual(len(compact["prices"]["X"]), 2)
            full = load_briefing_market_data(source, cache_dir=root / "cache", as_of="2026-12-21", max_points=2)
            self.assertEqual(len(full["prices"]["X"]), 7)


class OpportunityScopeReviewFixTests(unittest.TestCase):
    def test_empty_explicit_scope_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            analyses = root / "analyses"
            analyses.mkdir()
            (analyses / "MSFT.json").write_text(json.dumps(make_analysis(ticker="MSFT", as_of="2026-12-20", price=80.0, base_value=120.0, publishable=True)), encoding="utf-8")
            inventory = build_research_inventory(
                [{"issuer_id": "issuer_msft", "ticker": "MSFT", "canonical_ticker": "MSFT", "analysis_ticker": "MSFT", "tickers": ["MSFT"], "research_eligible": True}],
                analyses_dir=str(analyses),
                cache_root=str(root / "cache"),
                as_of="2026-12-27",
            )
            self.assertEqual(identify_opportunities(inventory, portfolio_exposure={}, watchlist=[]), [])
            self.assertTrue(identify_opportunities(inventory, portfolio_exposure={"issuer_msft": {"weight": 0.1}}, watchlist=[]))


class PrivacyAndTransactionReviewFixTests(unittest.TestCase):
    def test_free_text_account_and_balance_are_redacted_and_detected(self) -> None:
        text = "Broker account U9876543 balance USD 12345.67 delayed; Position worth 50,000.00 EUR."
        scrubbed = redact_identifiers(text)
        self.assertNotIn("U9876543", scrubbed)
        self.assertNotIn("12345.67", scrubbed)
        self.assertNotIn("50,000.00", scrubbed)
        report = rich_report()
        report["limitations"].append(text)
        self.assertEqual(quality_summary(report)["overall"], "fail")
        public_json = json.dumps(public_report(report))
        exec_text = render_executive_text(report)
        for output in (public_json, exec_text):
            self.assertNotIn("U9876543", output)
            self.assertNotIn("12345.67", output)
            self.assertNotIn("50,000.00", output)

    def test_orchestrator_output_staging_failure_preserves_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = run_briefing(**_briefing_kwargs(root))
            self.assertTrue(base["state"]["committed"])
            with mock.patch.object(orchestrator_module, "_prepare_output_texts", side_effect=OSError("disk full")):
                failed = run_briefing(**_briefing_kwargs(root))
            self.assertEqual(failed["status"], "partial")
            self.assertFalse(failed["state"]["committed"])
            self.assertEqual(BriefingStateStore(root / "state").load_latest()["briefing_id"], base["briefing_id"])
            self.assertTrue(any("outputs could not be prepared" in item for item in failed["limitations"]))

    def test_portfolio_scope_change_establishes_new_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = run_briefing(**_briefing_kwargs(root))
            scoped = run_briefing(**_briefing_kwargs(root, base_currency="USD"))
            self.assertTrue(scoped["baseline"]["is_baseline"])
            self.assertTrue(scoped["baseline"]["scope_changed_from_previous"])
            self.assertIsNone(scoped["baseline"]["previous_briefing_id"])
            self.assertNotEqual(scoped["baseline"]["portfolio_scope"]["scope_id"], base["baseline"]["portfolio_scope"]["scope_id"])
            self.assertTrue(any("portfolio comparison scope changed" in item for item in scoped["limitations"]))

    def test_dev_briefing_run_quality_gate_reads_overall_status(self) -> None:
        fake = {
            "briefing_id": "BRF_TEST",
            "content_fingerprint": "fp",
            "status": "complete",
            "baseline": {},
            "session": {},
            "metrics": {},
            "portfolio": {},
            "developments": [],
            "theses": [],
            "opportunities": [],
            "decisions": {"trade_submitted": False},
            "research_priorities": [],
            "quality": {"overall": "fail"},
            "state": {},
            "limitations": [],
            "mode": {},
        }
        with mock.patch("invest.briefing.orchestrator.run_briefing", return_value=fake):
            result = STAGE_RUNNERS["briefing_run"]({})
        checks = {row["check"]: row["status"] for row in result["validation"]["checks"]}
        self.assertEqual(checks["quality_gate"], "fail")

    def test_live_refresh_failure_counts_one_attempt_and_falls_back_without_second_live_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = _briefing_kwargs(root, offline=False, refresh=True, conditions_path=None, refresh_fn=lambda: None)
            cached = root / "cached_conditions.json"
            cached.write_text('{"status":"ok","as_of":"2026-12-26","regional_conditions":{},"sector_conditions":{}}', encoding="utf-8")
            calls: list[bool] = []
            original = environment_module.build_environment

            def fake_build(*_args, **kwargs):
                calls.append(bool(kwargs.get("refresh")))
                if kwargs.get("refresh"):
                    raise RuntimeError("provider quota exceeded for account U9876543 balance USD 999.00")
                return original(
                    conditions_report=json.loads(cached.read_text()),
                    as_of=kwargs.get("as_of"),
                    offline=True,
                    previous_environment=kwargs.get("previous_environment"),
                    portfolio_positions=kwargs.get("portfolio_positions"),
                    events=kwargs.get("events"),
                    market_data=kwargs.get("market_data"),
                    timezone_name=kwargs.get("timezone_name"),
                )

            with mock.patch.object(environment_module, "build_environment", side_effect=fake_build), mock.patch.object(orchestrator_module, "_latest_cached_conditions", return_value=cached):
                report = run_briefing(**args)
            self.assertEqual(calls, [True, False])
            self.assertEqual(report["metrics"]["provider_requests"], 2)
            self.assertEqual(report["metrics"]["ai_calls"], 0)
            combined = json.dumps(public_report(report))
            self.assertNotIn("U9876543", combined)
            self.assertNotIn("999.00", combined)


class ValuationProductionShapeReviewFixTests(unittest.TestCase):
    def test_compare_valuations_exposes_flat_validator_renderer_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            analyses = root / "analyses"
            analyses.mkdir()
            issuers = [{"issuer_id": "issuer_msft", "ticker": "MSFT", "canonical_ticker": "MSFT", "analysis_ticker": "MSFT", "tickers": ["MSFT"], "research_eligible": True}]
            (analyses / "MSFT.json").write_text(json.dumps(make_analysis(ticker="MSFT", as_of="2026-12-20", price=100.0, base_value=120.0, publishable=True)), encoding="utf-8")
            baseline_inventory = build_research_inventory(issuers, analyses_dir=str(analyses), cache_root=str(root / "cache"), as_of="2026-12-20")
            previous_state = build_company_state_payload(baseline_inventory)
            (analyses / "MSFT.json").write_text(json.dumps(make_analysis(ticker="MSFT", as_of="2026-12-26", price=80.0, base_value=130.0, publishable=True)), encoding="utf-8")
            next_inventory = build_research_inventory(issuers, analyses_dir=str(analyses), cache_root=str(root / "cache"), as_of="2026-12-27")
            rows = compare_valuations(previous_state, next_inventory, as_of="2026-12-27")
            self.assertTrue(rows)
            row = rows[0]
            for key in ("valuation_gap", "price_change", "value_change", "market_price", "intrinsic_value", "valuation_status", "status"):
                self.assertIn(key, row)
            self.assertAlmostEqual(row["market_price"], 80.0)
            self.assertAlmostEqual(row["intrinsic_value"], 130.0)
            self.assertAlmostEqual(row["valuation_gap"], 130.0 / 80.0 - 1.0, places=5)
            validator = validate_briefing_report({"valuation_attribution": rows, "schema": "test", "metrics": {}, "developments": [], "summary": {}})
            gap_checks = [check for check in validator["checks"] if check.get("check") == "valuation_gap"]
            self.assertTrue(gap_checks)
            self.assertEqual(gap_checks[0]["status"], "pass")


if __name__ == "__main__":
    unittest.main()
