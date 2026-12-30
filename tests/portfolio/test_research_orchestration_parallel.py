"""Parallel portfolio research execution and adaptive rate-limit tests (offline)."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from invest import cli
from invest.cli import build_parser
from invest.errors import QuotaExhaustedError
from invest.portfolio.memory_probe import MemorySample
from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

AS_OF = "2026-12-29"
_GIB = 1 << 30


def _healthy_memory() -> MemorySample:
    return MemorySample(
        mem_total_bytes=16 * _GIB,
        mem_available_bytes=12 * _GIB,
        effective_available_bytes=12 * _GIB,
        reference_total_bytes=16 * _GIB,
        source="fake",
    )


def _issuer(identifier: str, weight: float = 1.0) -> dict:
    return {
        "issuer_id": identifier,
        "ticker": identifier,
        "symbol": identifier,
        "name": f"{identifier} Co",
        "issuer_name": f"{identifier} Co",
        "asset_class": "equity",
        "research_eligible": True,
        "nav_weight": weight,
    }


def _analysis(ticker: str) -> dict:
    return {
        "ticker": ticker,
        "as_of": AS_OF,
        "research_depth": "standard",
        "identity": {"ticker": ticker, "name": f"{ticker} Co", "cik": "123"},
        "market": {"ticker": ticker, "price": 10.0, "price_currency": "USD"},
        "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": ticker}},
        "research": {
            "business": {"summary": "operating company"},
            "management_and_governance": {"ok": True},
            "management_guidance_and_accuracy": {"ok": True},
        },
        "valuation": {"base_value_per_share": 12.0},
        "peers": {"rows": [{"ticker": "P"}]},
        "dependencies": {"dependencies": []},
        "red_flags": {"items": []},
        "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
        "publication": {"point_estimate_publishable": True},
    }


class ParallelExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.analyses = self.root / "analyses"
        self.cache = self.root / "cache"
        self.analyses.mkdir()

    def _plan(self, identifiers: list[str], *, budget: float = 10.0):
        return build_research_plan(
            [_issuer(identifier, 1.0 / len(identifiers)) for identifier in identifiers],
            analyses_dir=self.analyses,
            cache_root=self.cache,
            as_of=AS_OF,
            mode="standard",
            budget_eur=budget,
        )

    def test_cli_parallelize_defaults_to_four_and_accepts_override(self):
        parser = build_parser()
        default = parser.parse_args(["portfolio", "analyze", "--latest"])
        self.assertIsNone(default.parallelize)
        enabled = parser.parse_args(["portfolio", "analyze", "--latest", "--parallelize"])
        self.assertEqual(enabled.parallelize, 4)
        explicit = parser.parse_args(["portfolio", "analyze", "--latest", "--parallelize", "2"])
        self.assertEqual(explicit.parallelize, 2)

    def test_cli_handler_forwards_parallelize_to_integrated_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = build_parser().parse_args(
                ["portfolio", "analyze", "--latest", "--offline", "--format", "text", "--out-dir", tmp, "--parallelize", "3"]
            )
            report = {"integrated": {}}
            with (
                mock.patch("invest.cli._portfolio_inputs", return_value=({"as_of": AS_OF}, {"as_of": AS_OF})),
                mock.patch("invest.cli.economic_factor_exposure_analysis", return_value=None),
                mock.patch("invest.analysis.news_events.refresh_portfolio_news_events", return_value={"mode": "cache_only"}),
                mock.patch("invest.portfolio.integrated.build_integrated_analysis", return_value=report) as build,
                mock.patch("invest.portfolio.integrated.write_integrated_reports", return_value={}),
                redirect_stdout(StringIO()),
            ):
                cli._handle_portfolio_analyze(args)
            kwargs = build.call_args.kwargs
            self.assertEqual(kwargs.get("parallelize"), 3)
            self.assertEqual(kwargs.get("max_workers"), 3)

    def test_execute_runs_companies_concurrently_after_earned_slots(self):
        plan = self._plan([f"C{index}" for index in range(6)])
        lock = threading.Lock()
        active = 0
        max_active = 0
        starts = 0
        reached_three = threading.Event()

        def acquire(stub):
            nonlocal active, max_active, starts
            with lock:
                active += 1
                starts += 1
                start_index = starts
                max_active = max(max_active, active)
                if active >= 3:
                    reached_three.set()
            if start_index == 2:
                time.sleep(0.3)
            elif start_index == 3:
                time.sleep(0.6)
            elif start_index >= 4:
                reached_three.wait(timeout=5.0)
            with lock:
                active -= 1
            return {"analysis": _analysis(stub["ticker"]), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        with mock.patch("invest.portfolio.research_orchestration._MEMORY_SAMPLE_INTERVAL_SECONDS", 0.02):
            result = execute_research_plan(
                plan,
                offline=False,
                acquire_fn=acquire,
                cache_root=self.cache,
                analyses_dir=self.analyses,
                as_of=AS_OF,
                budget_eur=10.0,
                max_workers=4,
                memory_sampler=_healthy_memory,
            )
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["parallelization"]["requested_workers"], 4)
        # Requested workers are a ceiling: one issuer is admitted first and
        # each further concurrent slot is earned by completed attempts under
        # healthy headroom since the previous increase.
        self.assertEqual(result["parallelization"]["initial_workers"], 1)
        self.assertEqual(result["parallelization"]["startup_workers"], 1)
        self.assertGreaterEqual(result["parallelization"]["peak_effective_workers"], 3)
        self.assertEqual(max_active, 3)
        self.assertEqual([row["status"] for row in result["issuers"]], ["researched"] * 6)

    def test_rate_limit_reduces_parallelism_and_retries_successfully(self):
        plan = self._plan([f"R{index}" for index in range(6)])
        lock = threading.Lock()
        attempts: dict[str, int] = {}
        active = 0
        max_active_after_first_retry = 0
        saw_retry = threading.Event()

        def acquire(stub):
            nonlocal active, max_active_after_first_retry
            ticker = stub["ticker"]
            with lock:
                attempts[ticker] = attempts.get(ticker, 0) + 1
                attempt = attempts[ticker]
                active += 1
                if saw_retry.is_set():
                    max_active_after_first_retry = max(max_active_after_first_retry, active)
            try:
                if attempt == 1:
                    raise QuotaExhaustedError("provider HTTP 429 rate limit")
                saw_retry.set()
                return {"analysis": _analysis(ticker), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}
            finally:
                with lock:
                    active -= 1

        with (
            mock.patch("invest.portfolio.research_orchestration._RATE_LIMIT_BACKOFF_BASE_SECONDS", 0.0),
            mock.patch("invest.portfolio.research_orchestration._MEMORY_SAMPLE_INTERVAL_SECONDS", 0.02),
        ):
            result = execute_research_plan(
                plan,
                offline=False,
                acquire_fn=acquire,
                cache_root=self.cache,
                analyses_dir=self.analyses,
                as_of=AS_OF,
                budget_eur=10.0,
                max_workers=4,
                memory_sampler=_healthy_memory,
            )
        self.assertEqual(result["status"], "complete")
        self.assertTrue(all(count >= 2 for count in attempts.values()))
        parallel = result["parallelization"]
        self.assertGreaterEqual(parallel["rate_limit_events"], 1)
        self.assertGreaterEqual(parallel["rate_limit_retries"], 1)
        self.assertEqual(parallel["initial_workers"], 1)
        self.assertEqual(parallel["rate_limit_limit"], 1)
        self.assertLess(parallel["rate_limit_limit"], parallel["requested_workers"])
        self.assertLessEqual(max_active_after_first_retry, max(1, parallel["final_workers"]))
        self.assertEqual([row["status"] for row in result["issuers"]], ["researched"] * 6)

    def test_provider_quota_outcome_retries_and_reduces_concurrency(self):
        plan = self._plan(["Q1", "Q2", "Q3", "Q4", "Q5"])
        lock = threading.Lock()
        attempts: dict[str, int] = {}

        def acquire(stub):
            ticker = stub["ticker"]
            with lock:
                attempts[ticker] = attempts.get(ticker, 0) + 1
                attempt = attempts[ticker]
            if attempt == 1:
                return {"analysis": None, "limitation": "provider_quota: rate limit exceeded", "actual_cost_eur": 0.0, "source": None}
            return {"analysis": _analysis(ticker), "source": "live_analysis", "auto_analyzed": True, "actual_cost_eur": 0.0}

        with (
            mock.patch("invest.portfolio.research_orchestration._RATE_LIMIT_BACKOFF_BASE_SECONDS", 0.0),
            mock.patch("invest.portfolio.research_orchestration._MEMORY_SAMPLE_INTERVAL_SECONDS", 0.02),
        ):
            result = execute_research_plan(
                plan,
                offline=False,
                acquire_fn=acquire,
                cache_root=self.cache,
                analyses_dir=self.analyses,
                as_of=AS_OF,
                budget_eur=10.0,
                max_workers=4,
                memory_sampler=_healthy_memory,
            )
        self.assertEqual(result["status"], "complete")
        self.assertTrue(all(count >= 2 for count in attempts.values()))
        self.assertEqual(result["parallelization"]["initial_workers"], 1)
        self.assertLess(result["parallelization"]["rate_limit_limit"], result["parallelization"]["requested_workers"])
        self.assertEqual([row["status"] for row in result["issuers"]], ["researched"] * 5)


if __name__ == "__main__":
    unittest.main()
