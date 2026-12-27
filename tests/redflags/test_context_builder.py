"""Tests for the production red-flag context builder (offline, deterministic)."""

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from invest.redflags.context_builder import (
    attach_redflags_to_analysis,
    build_payload_from_analysis,
    build_payload_from_financial_package,
    history_timeframe,
    load_or_analyze,
    payload_for_cli,
)
from invest.redflags.service import run_red_flags

try:  # package import (``python -m unittest tests.redflags...``)
    from . import _builder_fixtures as fixtures
except ImportError:  # ``unittest discover -s tests/redflags`` imports modules top-level
    import _builder_fixtures as fixtures  # type: ignore[no-redef]

REPO_ROOT = Path(__file__).resolve().parents[2]
AAPL_CACHE = REPO_ROOT / ".cache" / "reports" / "research" / "aapl.json"

# Immutable fixture templates built once per module; each test deep-copies so a
# builder mutating its input cannot leak state into another test.
_RICH_TEMPLATE = fixtures.rich_analysis()
_MANIPULATED_TEMPLATE = fixtures.manipulated_analysis()


def _rich_analysis():
    return copy.deepcopy(_RICH_TEMPLATE)


def _manipulated_analysis():
    return copy.deepcopy(_MANIPULATED_TEMPLATE)


class HistoryTimeframeTests(unittest.TestCase):
    """Requested-vs-available history windows and their explicit limitations."""

    def test_short_history_emits_explicit_limitations(self):
        timeframe = history_timeframe(2, 0)
        self.assertEqual(timeframe["annual"]["available"], 2)
        self.assertEqual(timeframe["annual"]["status"], "short")
        self.assertEqual(timeframe["quarterly"]["status"], "short")
        self.assertEqual(len(timeframe["limitations"]), 2)
        self.assertIn("5-10 annual", timeframe["limitations"][0])
        self.assertIn("8-12 quarterly", timeframe["limitations"][1])

    def test_adequate_history_has_no_limitations(self):
        timeframe = history_timeframe(7, 10)
        self.assertEqual(timeframe["annual"]["status"], "adequate")
        self.assertEqual(timeframe["quarterly"]["status"], "adequate")
        self.assertEqual(timeframe["limitations"], [])


class SyntheticBuilderTests(unittest.TestCase):
    """Builder behaviour on deterministic, fully controlled analysis fixtures."""

    def test_build_payload_from_financial_package(self):
        analysis = _rich_analysis()
        package = analysis["financial_package"]
        payload = build_payload_from_financial_package(package, market=analysis["market"], ticker="RICH", as_of=analysis["as_of"])

        self.assertEqual(payload["issuer_id"], "RICH")
        self.assertAlmostEqual(payload["facts"]["revenue"], 1000.0)
        self.assertAlmostEqual(payload["prior_facts"]["revenue"], 950.0)
        self.assertEqual(len(payload["history"]["revenue"]), 5)
        self.assertAlmostEqual(payload["metrics"]["net_debt"], 150.0)
        self.assertAlmostEqual(payload["metrics"]["ebitda"], 260.0)
        self.assertAlmostEqual(payload["metrics"]["free_cash_flow"], 200.0)
        self.assertAlmostEqual(payload["metrics"]["fcf_conversion"], 200.0 / 142.5)
        self.assertAlmostEqual(payload["metrics"]["gross_margin"], 0.40)
        self.assertAlmostEqual(payload["metrics"]["operating_margin"], 0.19)
        self.assertAlmostEqual(payload["metrics"]["dso"], 150.0 / 1000.0 * 365.0)
        self.assertAlmostEqual(
            payload["metrics"]["prior_cash_conversion_cycle"],
            (140.0 / 950.0 * 365.0) + (115.0 / 580.0 * 365.0) - (175.0 / 580.0 * 365.0),
        )
        self.assertNotIn("wacc", payload["metrics"])  # no valuation section in the lighter path
        self.assertEqual(payload["period_end"], "2025-12-31")
        self.assertTrue(payload["extra"]["analysis_available"])
        self.assertEqual(payload["extra"]["provenance"]["reporting_currency"], "USD")
        self.assertEqual(payload["extra"]["provenance"]["unit"], "USD_m")
        self.assertEqual(payload["extra"]["provenance"]["accounting_standard"], "US_GAAP")
        self.assertEqual(payload["facts"]["_evidence_ids"]["revenue"], "FACT_RICH_REVENUE")
        working_capital_id = payload["facts"]["_evidence_ids"]["working_capital"]
        self.assertIn(working_capital_id, payload["evidence"])
        self.assertEqual(payload["evidence"][working_capital_id]["kind"], "derived_fact")

    def test_clean_rich_payload_is_allowed_or_explicit_limitation(self):
        payload = build_payload_from_analysis(
            _rich_analysis(),
            governance=fixtures.governance_clean(),
            capital=fixtures.capital_clean(),
            industry="industrials",
        )
        payload["business"] = fixtures.business_clean()
        payload["extra"]["filings_complete"] = True
        payload["extra"]["governance_filings"]["annual_reports_retrieved"] = True

        result = run_red_flags(payload)
        self.assertIn(result["coverage"]["overall"], ("fully_assessed", "partially_assessed"))
        self.assertIn(result["assessment"]["purchase_eligibility"], ("allowed", "limitation"))
        self.assertFalse(any(f.status.value in ("warning", "serious", "critical") for f in result["findings"]))

    def test_manipulated_payload_is_not_allowed(self):
        payload = build_payload_from_analysis(
            _manipulated_analysis(),
            governance=fixtures.governance_clean(),
            capital=fixtures.capital_clean(),
            industry="industrials",
        )
        payload["business"] = fixtures.business_clean()
        payload["extra"]["filings_complete"] = True
        payload["extra"]["governance_filings"]["annual_reports_retrieved"] = True
        payload["extra"]["restatements"] = [{"summary": "Revenue recognition restatement", "material": True}]

        result = run_red_flags(payload)
        self.assertNotEqual(result["assessment"]["purchase_eligibility"], "allowed")
        accounting = result["coverage"]["categories"]["accounting_and_financial_quality"]
        self.assertIn(accounting["state"], ("partially_assessed", "fully_assessed"))
        statuses = {finding.rule_id: finding.status.value for finding in result["findings"]}
        self.assertEqual(statuses["ACC_RECEIVABLES"], "warning")
        self.assertIn(statuses["ACC_CASH_CONVERSION"], ("warning", "serious", "critical"))
        self.assertIn(statuses["ACC_LEVERAGE"], ("warning", "serious", "critical"))

    def test_attach_redflags_to_analysis_returns_embeddable_result(self):
        result = attach_redflags_to_analysis(_rich_analysis())
        self.assertEqual(result["issuer_id"], "RICH")
        self.assertIn("coverage", result)
        self.assertIn("assessment", result)
        self.assertGreater(result["summary"]["total"], 10)


class CliPayloadTests(unittest.TestCase):
    """Replay and offline behaviour required by the CLI helper."""

    def test_payload_for_cli_replay_context(self):
        replay = {
            "issuer_id": "ACME",
            "industry": "industrials",
            "facts": {"revenue": 1000.0, "net_income": 50.0, "operating_cash_flow": 20.0},
            "capital": {"net_share_reduction": -0.10},
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "context.json"
            path.write_text(json.dumps(replay), encoding="utf-8")
            payload = payload_for_cli("ACME", context_path=path, cache_dir=Path(directory) / "cache", as_of="2026-01-01", allow_live=True)
        self.assertEqual(payload["issuer_id"], "ACME")
        self.assertEqual(payload["facts"]["revenue"], 1000.0)
        self.assertEqual(payload["industry"], "industrials")

    def test_payload_for_cli_offline_without_analysis_is_unassessed(self):
        with TemporaryDirectory() as directory:
            payload = payload_for_cli("ZZZZ", context_path=None, cache_dir=Path(directory) / "cache", as_of="2026-01-01", allow_live=False)
        self.assertEqual(payload["issuer_id"], "ZZZZ")
        self.assertEqual(payload["facts"], {})
        self.assertTrue(payload["extra"]["limitations"])
        self.assertIn("offline", payload["extra"]["limitations"][0])

        result = run_red_flags(payload)
        self.assertEqual(result["coverage"]["overall"], "unassessed")
        self.assertEqual(result["assessment"]["purchase_eligibility"], "unassessed")


class LoadOrAnalyzeTests(unittest.TestCase):
    """Cached-analysis fallback and governance-block merging."""

    def test_failure_uses_cached_analysis_and_merges_governance(self):
        analysis = fixtures.rich_analysis()
        block = {
            "governance": fixtures.governance_clean(),
            "filings": {
                "annual_reports_retrieved": True,
                "proxy_retrieved": True,
                "insider_forms_retrieved": True,
                "internal_control_retrieved": True,
                "enforcement_retrieved": True,
                "annual_periods": 5,
                "quarterly_periods": 10,
                "source": "fixture",
            },
            "evidence": {"GOV_TEST": {"evidence_id": "GOV_TEST", "kind": "proxy_excerpt", "quote": "fixture governance evidence", "published_at": "2026-02-15"}},
            "limitations": ["governance fixture limitation"],
        }

        def governance_fetcher(issuer, *, http=None, as_of=None):  # pylint: disable=unused-argument
            self.assertEqual(issuer["ticker"], "RICH")
            return block

        with TemporaryDirectory() as directory, patch.dict("os.environ", {"SEC_USER_AGENT_CONTACT": "builder-tests@example.com"}):
            cache = Path(directory) / "cache"
            cache.mkdir(parents=True)
            (cache / "analysis.json").write_text(json.dumps(analysis), encoding="utf-8")
            with patch("invest.analysis.orchestrator.analyze_ticker", side_effect=RuntimeError("network down")):
                payload = load_or_analyze("RICH", cache, as_of="2026-03-31", governance_fetcher=governance_fetcher)

        self.assertAlmostEqual(payload["facts"]["revenue"], 1000.0)
        self.assertEqual(payload["governance"]["auditor"]["name"], "Example LLP")
        self.assertTrue(payload["extra"]["governance_filings"]["proxy_retrieved"])
        self.assertIn("GOV_TEST", payload["evidence"])
        self.assertEqual(payload["metrics"]["auditor_changed_recently"], False)
        self.assertTrue(any("reused cached analysis" in limitation for limitation in payload["extra"]["limitations"]))
        self.assertTrue(any("governance fixture limitation" in limitation for limitation in payload["extra"]["limitations"]))


@unittest.skipUnless(AAPL_CACHE.is_file(), "cached AAPL analysis is not present")
class CachedAnalysisTests(unittest.TestCase):
    """End-to-end payload/coverage checks against the recorded AAPL analysis."""

    @classmethod
    def setUpClass(cls):
        cls.analysis = json.loads(AAPL_CACHE.read_text(encoding="utf-8"))
        cls.payload = build_payload_from_analysis(cls.analysis)
        inputs = cls.analysis["financial_package"]["company_inputs"]
        cls.inputs = inputs
        cls.expected_revenue = float(inputs["facts"]["revenue"]["value_m"])

    def test_canonical_facts_history_and_provenance(self):
        payload = self.payload
        self.assertEqual(payload["issuer_id"], "AAPL")
        self.assertAlmostEqual(payload["facts"]["revenue"], self.expected_revenue)
        self.assertIsNotNone(payload["prior_facts"]["revenue"])

        series = payload["history"]["revenue"]
        self.assertGreaterEqual(len(series), 2)
        self.assertEqual([period for period, _ in series], sorted(period for period, _ in series))
        self.assertAlmostEqual(series[-1][1], self.expected_revenue)

        evidence_id = payload["facts"]["_evidence_ids"]["revenue"]
        self.assertEqual(evidence_id, "FACT_AAPL_REVENUE")
        reference = payload["evidence"][evidence_id]
        self.assertTrue(reference["source_url"])
        self.assertIn("sec.gov", reference["source_url"])
        self.assertTrue(reference["published_at"])

        provenance = payload["extra"]["provenance"]
        self.assertEqual(provenance["reporting_currency"], "USD")
        self.assertEqual(provenance["unit"], "USD_m")
        self.assertEqual(provenance["accounting_standard"], "US_GAAP")
        self.assertEqual(provenance["annual_filing"]["form"], "10-K")
        self.assertEqual(provenance["fact_provenance"]["revenue"]["source_metric"], "revenue")

        for metric in ("wacc", "net_debt", "ebitda", "free_cash_flow", "fcf_conversion", "roic", "operating_margin"):
            self.assertIn(metric, payload["metrics"])
        self.assertAlmostEqual(
            payload["metrics"]["net_debt"],
            payload["facts"]["total_debt"] - payload["facts"]["cash_and_equivalents"] - payload["facts"]["short_term_investments"],
        )
        self.assertNotIn("gross_margin", payload["metrics"])  # COGS is not reported in the cached package

        timeframe = payload["extra"]["timeframe"]
        self.assertLess(timeframe["annual"]["available"], 5)
        self.assertTrue(timeframe["limitations"])
        self.assertFalse(timeframe["quarterly_available"])
        self.assertTrue(any("quarterly" in limitation for limitation in payload["extra"]["limitations"]))

    def test_cached_analysis_payload_runs_through_service_with_assessed_coverage(self):
        # One service run backs both the coverage and service-entry assertions.
        result = run_red_flags(self.payload)
        accounting = result["coverage"]["categories"]["accounting_and_financial_quality"]
        self.assertIn(accounting["state"], ("partially_assessed", "fully_assessed"))
        self.assertNotIn(result["coverage"]["overall"], ("unassessed", "insufficient_evidence"))
        self.assertEqual(result["issuer_id"], "AAPL")
        self.assertGreater(result["summary"]["total"], 20)
        self.assertNotEqual(result["assessment"]["purchase_eligibility"], "allowed")

    def test_payload_for_cli_replays_raw_analysis_file(self):
        with TemporaryDirectory() as directory:
            payload = payload_for_cli("AAPL", context_path=AAPL_CACHE, cache_dir=Path(directory) / "cache", as_of=None, allow_live=False)
        self.assertEqual(payload["issuer_id"], "AAPL")
        self.assertAlmostEqual(payload["facts"]["revenue"], self.expected_revenue)
        self.assertTrue(payload["extra"]["analysis_available"])


if __name__ == "__main__":
    unittest.main()


class ShareCountScaleTests(unittest.TestCase):
    def test_mixed_unit_share_series_is_sanitised(self):
        from invest.redflags.context_builder import _consistent_share_series

        # Netflix-like: a 432 (millions) point mixed with ~4200 (thousands) points.
        series = [("2023-12-31", 432.7), ("2024-12-31", 4277.5), ("2025-12-31", 4222.1)]
        clean = _consistent_share_series(series)
        self.assertEqual([p for p, _ in clean], ["2024-12-31", "2025-12-31"])

    def test_spurious_dilution_is_not_reported(self):
        from invest.redflags.context_builder import _derive_capital

        history = {
            "shares_outstanding": [("2023-12-31", 432.7), ("2024-12-31", 4277.5), ("2025-12-31", 4222.1)],
            "diluted_shares": [("2023-12-31", 4494.9), ("2024-12-31", 4392.6), ("2025-12-31", 4343.8)],
        }
        capital = _derive_capital({}, {}, history)
        # ~3% net reduction from consistent diluted shares, NOT an 851% swing
        self.assertLess(abs(capital.get("net_share_reduction", 0)), 0.1)
        self.assertFalse(capital.get("net_share_reduction_uncertain", False))
