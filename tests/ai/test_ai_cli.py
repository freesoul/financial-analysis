"""Milestone 7.3.5 — `invest ai` CLI group + analyze --estimate-only (offline)."""

from __future__ import annotations

import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from invest.ai.cli import aggregate, estimate_ticker, handle_ai_budget, handle_ai_diagnostics, handle_ai_usage
from invest.ai.usage_ledger import LedgerRecord, UsageLedger, utc_now_iso


def _rec(role, cost, ticker, cache_source="none"):
    return LedgerRecord(
        timestamp=utc_now_iso(),
        role=role,
        model="gpt-6.1-terra",
        status="ok",
        ticker=ticker,
        stage="analysis",
        purpose=role,
        input_tokens=1000,
        cached_input_tokens=0,
        output_tokens=100,
        reasoning_tokens=0,
        cost_usd=cost,
        cost_eur=cost,
        cache_source=cache_source,
        latency_ms=5.0,
        prompt_version="v1",
        repair=False,
        error="",
    )


class _Args:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class AiCliTests(unittest.TestCase):
    def test_estimate_uses_depth_default_without_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = estimate_ticker("NFLX", "deep", usage_root=Path(tmp))
            self.assertEqual(result["basis"], "depth_default")
            self.assertGreater(result["expected_eur"], 0.0)
            self.assertGreater(result["upper_bound_eur"], result["expected_eur"])

    def test_estimate_uses_ledger_history_for_ticker(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = UsageLedger(Path(tmp))
            ledger.append(_rec("forecast", 0.02, "ADBE"))
            ledger.append(_rec("classification", 0.01, "ADBE"))
            result = estimate_ticker("ADBE", "standard", usage_root=Path(tmp))
            self.assertEqual(result["basis"], "ledger_history")
            # The estimate re-prices recorded tokens at current rates (not the stored cost).
            self.assertGreater(result["expected_eur"], 0.0)
            self.assertEqual(result["calls"], 13)
            self.assertGreater(estimate_ticker("ADBE", "deep", usage_root=Path(tmp))["expected_eur"], result["expected_eur"])

    def test_usage_and_budget_render_from_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = UsageLedger(Path(tmp))
            ledger.append(_rec("forecast", 0.02, "NFLX"))
            ledger.append(_rec("classification", 0.01, "NFLX", cache_source="local_cache"))
            args = _Args(usage_root=tmp, by="role", period="all", output=None, output_format="json")
            handle_ai_usage(args)  # exercises aggregation + render path
            agg = aggregate(ledger.read(), group_by="role")
            # Only the billed forecast costs money; local-cache classification is free.
            self.assertAlmostEqual(agg["totals"]["cost_eur"], 0.02)
            handle_ai_budget(_Args(usage_root=tmp, period="month", budget=1.0, output=None, output_format="json"))

    def test_diagnostics_reports_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            handle_ai_diagnostics(_Args(usage_root=tmp, output=None, output_format="json"))


class AnalyzeEstimateOnlyTests(unittest.TestCase):
    def test_estimate_only_flag_makes_no_client(self):
        # --estimate-only must short-circuit before any OpenAI client / network is built.
        from invest import cli

        called = {}

        def _boom(*_a, **_k):
            called["client"] = True
            raise AssertionError("OpenAIClient must not be constructed for --estimate-only")

        original = cli.OpenAIClient
        cli.OpenAIClient = _boom  # type: ignore[assignment]
        try:
            args = _Args(
                ticker=["NFLX"],
                estimate_only=True,
                research_depth="standard",
                as_of=None,
                cache_dir=None,
                refresh=False,
                reporting_currency=None,
                budget_eur=5.0,
                stability_runs=0,
                stability_tickers=None,
                stability_budget=0.75,
                no_ai_cache=False,
                max_ai_calls=None,
                refresh_tickers=None,
                exchange=None,
                output=None,
                report=None,
                analyze_format="text",
            )
            output = StringIO()
            with redirect_stdout(output):
                rc = cli._handle_analyze(args)  # pylint: disable=protected-access
            self.assertEqual(rc, 0)
            self.assertIn("AI cost estimate for NFLX", output.getvalue())
            self.assertNotIn("client", called)
        finally:
            cli.OpenAIClient = original  # type: ignore[assignment]


if __name__ == "__main__":
    unittest.main()
