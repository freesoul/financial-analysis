# pylint: disable=missing-class-docstring,missing-function-docstring,import-outside-toplevel,line-too-long,too-many-lines,too-many-public-methods,too-many-locals,too-many-statements,unused-variable,invalid-name
# pylint: disable=too-many-lines,line-too-long,too-many-return-statements,too-many-statements,too-many-branches,too-many-locals,too-many-arguments,too-many-positional-arguments,too-many-instance-attributes,duplicate-code,unused-argument
"""Portfolio event exposure, cross-company reuse, CLI and isolated component stage tests (7.5.4B)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from invest.analysis.event_portfolio import aggregate_portfolio_event_exposure, render_event_portfolio_briefing, resolve_event_portfolio_positions
from invest.analysis.event_transmission import build_economic_relationship
from invest.dev.stages import STAGE_ALIASES, STAGE_RUNNERS, run_stage

PORTFOLIO = {
    "as_of": "2026-12-25",
    "totals": {"total_net_assets": 10000.0},
    "positions": [
        {"issuer_id": "ACME", "ticker": "ACME", "name": "Acme Corp", "nav": 3000.0},
        {"issuer_id": "SAFE", "ticker": "SAFE", "name": "Safe Corp", "nav": 2000.0},
        {"issuer_id": "FUND", "ticker": "FUND", "name": "Broad Fund", "nav": 2500.0, "fund_like": True, "research_eligible": False},
        {"issuer_id": "UNPROC", "ticker": "UNPROC", "name": "Unprocessed Co", "nav": 1500.0},
        {"issuer_id": "MISSING", "ticker": "MISSING", "name": "Unavailable Co", "nav": 1000.0},
    ],
    "lookthrough_holdings": [
        {"underlying_issuer": "ACME", "underlying_name": "Acme Corp", "exposure_value_base": 500.0, "verified": True, "fund_ticker": "FUND"},
        {"underlying_issuer": "MYSTERY", "exposure_value_base": 250.0, "verified": False, "fund_ticker": "FUND"},
    ],
}

ASSESSMENTS = [
    {
        "issuer_id": "ACME",
        "event_id": "EVT_EXPORT",
        "event_category": "export_control",
        "relevance": {"level": "material"},
        "direction": "adverse",
        "exposure_kind": "direct",
        "quantified_effect": 120.0,
        "verified": True,
        "verification_status": "verified_primary",
        "mechanism": "export restrictions",
        "factor": "revenue",
    },
    {
        "issuer_id": "SAFE",
        "event_id": "EVT_EXPORT",
        "event_category": "export_control",
        "relevance": {"level": "material"},
        "direction": "beneficial",
        "exposure_kind": "direct",
        "quantified_effect": 60.0,
        "verified": True,
        "verification_status": "verified_primary",
        "mechanism": "substitution",
        "factor": "revenue",
    },
    {
        "issuer_id": "FUND",
        "event_id": "EVT_EXPORT",
        "event_category": "export_control",
        "relevance": {"level": "contextual"},
        "direction": "adverse",
        "exposure_kind": "fund_lookthrough_verified",
        "quantified_effect": 25.0,
        "verified": True,
        "verification_status": "verified_primary",
        "mechanism": "look-through exposure",
    },
    {
        "issuer_id": "SAFE",
        "event_id": "EVT_TARIFF",
        "event_category": "tariff",
        "relevance": {"level": "material"},
        "direction": "adverse",
        "exposure_kind": "quantified_assumption_based",
        "quantified_effect": 40.0,
        "verified": False,
        "mean": "unverified",
        "mechanism": "tariff cost pass-through",
        "unresolved_inputs": ["company-specific tariff exposure share"],
    },
    {"issuer_id": "MISSING", "unavailable": True, "status": "unavailable"},
]


class PortfolioAggregationTests(unittest.TestCase):
    def test_positions_consolidate_by_issuer_and_lookthrough_never_adds_nav(self):
        resolved = resolve_event_portfolio_positions(PORTFOLIO)
        acme = next(row for row in resolved["positions"] if row["issuer_id"] == "ACME")
        self.assertEqual(acme["value"], 3000.0)
        self.assertEqual(acme["nav_weight_pct"], 30.0)
        self.assertEqual(acme["verified_lookthrough_value"], 500.0)
        self.assertNotAlmostEqual(acme["nav_weight_pct"], 35.0)  # look-through exposure is not added to NAV again
        mystery = next(row for row in resolved["positions"] if row["issuer_id"] == "MYSTERY")
        self.assertTrue(mystery["has_unverified_lookthrough"])
        self.assertEqual(resolved["total_nav"], 10000.0)

    def test_gross_adverse_beneficial_reconcile_and_categories_separate(self):
        report = aggregate_portfolio_event_exposure(PORTFOLIO, ASSESSMENTS)
        summary = report["exposure_summary"]
        self.assertAlmostEqual(summary["evidence_based"]["gross_adverse"], 145.0)  # ACME 120 + fund 25
        self.assertAlmostEqual(summary["evidence_based"]["gross_beneficial"], 60.0)
        self.assertAlmostEqual(summary["evidence_based"]["net"], -85.0)
        self.assertAlmostEqual(summary["assumption_based_scenario"]["gross_adverse"], 40.0)
        self.assertTrue(summary["assumption_based_scenario"]["not_disclosed_fact"])
        self.assertTrue(report["reconciliation"]["combined_separately_disclosed"]["reconciles"])
        self.assertAlmostEqual(report["reconciliation"]["combined_separately_disclosed"]["net"], -125.0)
        self.assertEqual(summary["verified_fund_lookthrough_exposures"], 1)
        self.assertEqual(summary["direct_holding_exposures"], 2)
        self.assertTrue(summary["intrinsic_value_changes_not_market_losses"])

    def test_nav_potentially_exposed_uses_explicit_denominator(self):
        report = aggregate_portfolio_event_exposure(PORTFOLIO, ASSESSMENTS)
        # ACME 30% + SAFE 20% + FUND 25% (contextual materiality 2) = 75%; UNPROC is unprocessed
        self.assertEqual(report["exposure_summary"]["nav_pct_potentially_exposed"], 75.0)

    def test_coverage_separates_processed_unprocessed_unavailable_unaffected(self):
        report = aggregate_portfolio_event_exposure(PORTFOLIO, ASSESSMENTS)
        coverage = report["coverage"]
        self.assertEqual(coverage["by_issuer_count"]["unprocessed"], 1)
        self.assertEqual(coverage["by_issuer_count"]["unavailable"], 1)
        self.assertEqual(coverage["by_issuer_count"]["processed"], 2)  # ACME, SAFE
        self.assertEqual(coverage["by_issuer_count"]["genuinely_unaffected"], 0)
        self.assertEqual(coverage["by_nav_weight_pct"]["unprocessed"], 15.0)
        self.assertEqual(coverage["by_nav_weight_pct"]["unavailable"], 10.0)
        self.assertTrue(coverage["absence_of_acquired_news_is_not_evidence_of_absence_of_risk"])
        self.assertEqual(coverage["unprocessed_issuers"], ["UNPROC"])
        self.assertEqual(coverage["unavailable_issuers"], ["MISSING"])

    def test_opposing_exposures_and_concentration_and_priorities(self):
        report = aggregate_portfolio_event_exposure(PORTFOLIO, ASSESSMENTS)
        opposing = report["opposing_exposures"]
        self.assertEqual(len(opposing), 1)
        self.assertEqual(opposing[0]["adverse_issuers"], ["ACME", "FUND"])
        self.assertEqual(opposing[0]["beneficial_issuers"], ["SAFE"])
        concentration = {group["dimension"]: group for group in report["concentration"]}
        self.assertEqual(concentration["event"]["top"][0]["key"], "EVT_EXPORT")
        self.assertTrue(report["investigation_priorities"])
        self.assertTrue(any(row["issuer_id"] in {"SAFE", "FUND"} for row in report["investigation_priorities"]))
        answers = report["answers"]
        self.assertIn("EVT_EXPORT", answers["what_changed"])
        self.assertTrue(answers["what_deserves_investigation_first"])
        self.assertTrue(answers["affected_businesses"])

    def test_overlapping_effects_are_reconciled_not_double_summed(self):
        assessments = [
            {
                "issuer_id": "ACME",
                "event_id": "EVT_1",
                "event_category": "tariff",
                "relevance": {"level": "material"},
                "direction": "adverse",
                "exposure_kind": "direct",
                "quantified_effect": 100.0,
                "verified": True,
                "verification_status": "verified_primary",
                "assessment_id": "AS_1",
                "overlaps_with": ["AS_1", "AS_2"],
            },
            {
                "issuer_id": "ACME",
                "event_id": "EVT_2",
                "event_category": "tariff",
                "relevance": {"level": "material"},
                "direction": "adverse",
                "exposure_kind": "direct",
                "quantified_effect": 80.0,
                "verified": True,
                "verification_status": "verified_primary",
                "assessment_id": "AS_2",
                "overlaps_with": ["AS_1", "AS_2"],
            },
        ]
        report = aggregate_portfolio_event_exposure(PORTFOLIO, assessments)
        self.assertTrue(report["reconciliation"]["overlapping_entries_not_double_summed"])
        self.assertAlmostEqual(report["exposure_summary"]["evidence_based"]["gross_adverse"], 100.0)
        cluster = report["reconciliation"]["overlap_reconciliation_clusters"][0]
        self.assertEqual(cluster["status"], "overlap_reconciled_not_summed")
        self.assertAlmostEqual(cluster["summed_amount_avoided"], 80.0)

    def test_unverified_lookthrough_and_qualitative_are_unresolved_not_quantified(self):
        assessments = [
            {
                "issuer_id": "FUND",
                "event_id": "EVT_LOOK",
                "event_category": "sanctions",
                "relevance": {"level": "material"},
                "direction": "adverse",
                "exposure_kind": "fund_lookthrough_verified",
                "verified": False,
                "verification_status": "single_source",
            },
            {
                "issuer_id": "SAFE",
                "event_id": "EVT_QUAL",
                "event_category": "litigation",
                "relevance": {"level": "material"},
                "direction": "mixed",
                "exposure_kind": "qualitative",
                "verified": False,
                "verification_status": "single_source",
            },
        ]
        report = aggregate_portfolio_event_exposure(PORTFOLIO, assessments)
        fund_entry = next(entry for entry in report["entries"] if entry["issuer_id"] == "FUND")
        self.assertEqual(fund_entry["exposure_kind"], "unmapped")  # unverified fund look-through downgraded
        self.assertEqual(report["exposure_summary"]["qualitative_exposures"], 1)
        self.assertGreater(report["exposure_summary"]["unmapped_exposures"], 0)
        self.assertTrue(report["unresolved"]["unverified_or_unmapped_exposures"] >= 2)

    def test_private_amounts_hidden_and_no_ai_transmission(self):
        report = aggregate_portfolio_event_exposure(PORTFOLIO, ASSESSMENTS, include_private_amounts=False)
        self.assertIsNone(report["portfolio"]["total_nav"])
        self.assertTrue(all(entry.get("nav_amount") is None for entry in report["entries"]))
        self.assertEqual(report["privacy"]["ai_calls"], 0)
        self.assertFalse(report["privacy"]["private_portfolio_data_transmitted"])
        self.assertTrue(report["privacy"]["deterministic_local_only"])
        briefing = render_event_portfolio_briefing(report)
        for phrase in ("Potentially exposed NAV", "Absence of acquired news", "Opposing exposures", "Concentration", "Investigate first", "Unresolved"):
            self.assertIn(phrase, briefing)
        self.assertNotIn("3000", briefing)  # no private absolute amount in briefing


class CombinedStageAndCliTests(unittest.TestCase):
    def test_all_sixteen_event_stages_are_registered_and_return_contract(self):
        registered = {
            "news_discovery",
            "news_document_acquisition",
            "news_relevance",
            "event_extraction",
            "event_deduplication",
            "event_verification",
            "event_timeline",
            "event_duration",
            "geopolitical_exposure",
            "economic_transmission",
            "event_financial_impact",
            "event_valuation_impact",
            "beneficiary_discovery",
            "thesis_changes",
            "event_portfolio_exposure",
            "event_cache_reuse",
        }
        self.assertTrue(registered <= set(STAGE_RUNNERS))
        self.assertEqual(STAGE_ALIASES["news_acquisition"], "news_document_acquisition")
        document = {
            "ticker": "ACME",
            "as_of": "2026-12-25",
            "identity": {"company_id": "ACME", "name": "Acme Corp", "tickers": ["ACME"]},
            "profile": {
                "description": "Chip equipment maker",
                "segments": [{"name": "lithography"}],
                "products": ["lithography equipment"],
                "geography_revenue": [{"country": "US"}, {"country": "CN"}],
                "countries_of_production": ["US", "NL"],
            },
            "event_bundle": {
                "as_of": "2026-12-25",
                "documents": [
                    {
                        "item_id": "ITEM_1",
                        "source_id": "sec_edgar",
                        "title": "Acme Corp announces export compliance review on lithography equipment",
                        "summary": "Acme announced an export compliance review for lithography equipment sales to restricted destinations effective 2027-01-01.",
                        "text": "Acme announced an export compliance review for lithography equipment sales to restricted destinations effective 2027-01-01.",
                        "url": "https://www.sec.gov/Archives/edgar/data/1/0001/8-k.htm",
                        "document_id": "0001-26-000001",
                        "published_at": "2026-12-01T10:00:00Z",
                        "discovered_at": "2026-12-02T00:00:00Z",
                        "accessible": True,
                        "publisher": "SEC EDGAR",
                        "entities": ["ACME"],
                        "jurisdiction": ["US"],
                        "products": ["lithography equipment"],
                        "event_category": "export_control",
                        "lifecycle_status": "effective",
                    }
                ],
                "relationships": [
                    build_economic_relationship(
                        event_id=None,
                        cause="export_control",
                        effect="revenue",
                        direction="negative",
                        mechanism="export license restriction",
                        scope="company",
                        financial_line="revenue",
                        company_id="ACME",
                        method="E",
                        affected_share=1.0,
                        magnitude=0.1,
                        assumption_range=[0.05, 0.15],
                        estimation_methodology="scenario assumption for stage validation",
                    )
                ],
                "beneficiary_candidates": [
                    {"company_id": "PEER1", "why_it_could_benefit": "Competitor export restriction diverts qualified orders", "evidence": [{"evidence_id": "E1"}], "available_capacity": "idle"}
                ],
                "thesis": {"origin": "user_authored", "statement": "Export exposure is limited", "issuer_id": "ACME"},
                "thesis_assessment_inputs": {"direction": "negative", "mechanism": "export restriction affects revenue", "evidence_ids": ["SEC-8K"], "affected_assumption": "limited export exposure"},
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            evidence_path = Path(tmp) / "acme_evidence.json"
            evidence_path.write_text(json.dumps(document), encoding="utf-8")
            for stage in sorted(registered - {"event_portfolio_exposure"}):
                payload = run_stage(stage, ticker="ACME", evidence=evidence_path, offline=True)
                for field in ("stage", "ticker", "inputs", "outputs", "validation", "source_references", "elapsed_seconds", "api_calls", "ai_calls", "ai_eur", "cache_hits", "cache_misses"):
                    self.assertIn(field, payload)
                self.assertEqual(payload["ai_calls"], 0)
                self.assertEqual(payload["api_calls"], 0)
                self.assertNotEqual(payload["validation"]["status"], "fail")
            portfolio_path = Path(tmp) / "portfolio_events.json"
            portfolio_path.write_text(
                json.dumps(
                    {
                        "as_of": "2026-12-25",
                        "positions": PORTFOLIO["positions"],
                        "totals": PORTFOLIO["totals"],
                        "lookthrough_holdings": PORTFOLIO["lookthrough_holdings"],
                        "issuer_event_assessments": ASSESSMENTS,
                    }
                ),
                encoding="utf-8",
            )
            payload = run_stage("event_portfolio_exposure", evidence=portfolio_path, offline=True)
            self.assertEqual(payload["stage"], "event_portfolio_exposure")
            self.assertEqual(payload["validation"]["status"], "pass")
            self.assertEqual(payload["ai_calls"], 0)

    def test_cli_news_events_and_portfolio_events_offline(self):
        from invest import cli

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            document = {
                "ticker": "ACME",
                "as_of": "2026-12-25",
                "identity": {"company_id": "ACME", "name": "Acme Corp", "tickers": ["ACME"]},
                "profile": {
                    "description": "Chip equipment maker",
                    "segments": [{"name": "lithography"}],
                    "products": ["lithography equipment"],
                    "geography_revenue": [{"country": "US"}],
                    "countries_of_production": ["US"],
                },
                "news_items": [],
            }
            evidence_path = tmp_path / "evidence.json"
            evidence_path.write_text(json.dumps(document), encoding="utf-8")
            cache_dir = tmp_path / "events_cache"
            news_out = tmp_path / "news.json"
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                rc = cli.main(["news", "ACME", "--evidence", str(evidence_path), "--cache-dir", str(cache_dir), "--offline", "--format", "json", "--output", str(news_out)])
            self.assertEqual(rc, 0)
            news_payload = json.loads(news_out.read_text(encoding="utf-8"))
            self.assertEqual(news_payload["ai_calls"], 0)
            self.assertIn("research_agenda", news_payload)
            events_out = tmp_path / "events.json"
            with redirect_stdout(io.StringIO()):
                rc = cli.main(["events", "ACME", "--evidence", str(evidence_path), "--cache-dir", str(cache_dir), "--offline", "--format", "json", "--output", str(events_out)])
            self.assertEqual(rc, 0)
            events_payload = json.loads(events_out.read_text(encoding="utf-8"))
            self.assertEqual(events_payload["ai_calls"], 0)
            self.assertIn("duration", events_payload)
            self.assertIn("geopolitical_exposure", events_payload)

            portfolio_path = tmp_path / "portfolio.json"
            portfolio_path.write_text(json.dumps(PORTFOLIO), encoding="utf-8")
            assessments_path = tmp_path / "assessments.json"
            assessments_path.write_text(json.dumps({"issuer_event_assessments": ASSESSMENTS}), encoding="utf-8")
            portfolio_out = tmp_path / "portfolio_events.json"
            out_dir = tmp_path / "briefing"
            with redirect_stdout(io.StringIO()):
                rc = cli.main(
                    [
                        "portfolio",
                        "events",
                        "--portfolio",
                        str(portfolio_path),
                        "--events-file",
                        str(assessments_path),
                        "--offline",
                        "--format",
                        "json",
                        "--out-dir",
                        str(out_dir),
                        "--output",
                        str(portfolio_out),
                    ]
                )
            self.assertEqual(rc, 0)
            portfolio_payload = json.loads(portfolio_out.read_text(encoding="utf-8"))
            self.assertEqual(portfolio_payload["privacy"]["ai_calls"], 0)
            self.assertIsNone(portfolio_payload["portfolio"]["total_nav"])
            self.assertTrue((out_dir / "portfolio_events_briefing.md").exists())

    def test_event_driven_thesis_changes_cli(self):
        from invest import cli

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            portfolio_path = tmp_path / "portfolio.json"
            portfolio_path.write_text(json.dumps(PORTFOLIO), encoding="utf-8")
            assessments = [
                {
                    "issuer_id": "ACME",
                    "event_id": "EVT_EXPORT",
                    "event_category": "export_control",
                    "relevance": {"level": "material"},
                    "direction": "adverse",
                    "exposure_kind": "direct",
                    "qualified_effect": None,
                    "thesis_change": {
                        "classification": "weakens_thesis",
                        "previous_belief": "limited export exposure",
                        "affected_assumption": "geographic exposure is unrestricted",
                        "reason_for_reassessment": "export licensing restricts material sales",
                        "confidence": "moderate",
                        "origin_preserved": True,
                        "trade_or_order_triggered": False,
                    },
                }
            ]
            assessments_path = tmp_path / "assessments.json"
            assessments_path.write_text(json.dumps({"issuer_event_assessments": assessments}), encoding="utf-8")
            output_path = tmp_path / "thesis_changes.json"
            with redirect_stdout(io.StringIO()):
                rc = cli.main(
                    [
                        "portfolio",
                        "thesis-changes",
                        "--event-driven",
                        "--portfolio",
                        str(portfolio_path),
                        "--events-file",
                        str(assessments_path),
                        "--offline",
                        "--format",
                        "json",
                        "--out-dir",
                        str(tmp_path / "out"),
                        "--output",
                        str(output_path),
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["count"], 1)
            self.assertTrue(payload["original_theses_unchanged"])
            self.assertFalse(payload["trade_or_order_triggered"])
            self.assertTrue(payload["thesis_changes"][0]["origin_preserved"])

    def test_cli_news_markdown_lists_sources_and_item_urls(self):
        from invest import cli

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cache_dir = tmp_path / "events_cache"
            cache_dir.mkdir()
            acquisition = {
                "schema": "m7_5_4b_news_acquisition_command_v1",
                "mode": "ACQUIRE_LIVE",
                "ticker": "ACME",
                "as_of": "2026-12-25",
                "source_acquisition": {
                    "schema": "m7_5_4b_source_acquisition_v1",
                    "as_of": "2026-12-25",
                    "summary": {"providers_attempted": 2, "providers_operational": 2, "unique_items": 2},
                    "results": [
                        {"source_id": "google_news_rss", "status": "operational", "query": "ACME announcement", "http_attempts": 1, "http_successes": 1, "items": [{"title": "Headline", "url": "https://news.example/headline"}]},
                        {"source_id": "finnhub", "status": "operational", "symbol": "ACME", "http_attempts": 1, "http_successes": 1, "items": [{"title": "Filing", "url": "https://finnhub.example/filing"}]},
                    ],
                    "items": [
                        {"title": "Headline", "source_id": "google_news_rss", "source_tier": "D", "published_at": "2026-12-24T10:00:00Z", "url": "https://news.example/headline", "discovery_only": True, "quality": {"claim_type": "event_reported", "evidence_status": "event_reported"}},
                        {"title": "Filing", "source_id": "finnhub", "source_tier": "C", "published_at": "2026-12-23T10:00:00Z", "url": "https://finnhub.example/filing", "discovery_only": False, "quality": {"claim_type": "reported_fact", "evidence_status": "announcement_verified"}},
                    ],
                },
            }
            (cache_dir / "acme_news_acquisition.json").write_text(json.dumps(acquisition), encoding="utf-8")
            output_path = tmp_path / "acme_news.md"
            with redirect_stdout(io.StringIO()):
                rc = cli.main(["news", "ACME", "--cache-dir", str(cache_dir), "--offline", "--format", "markdown", "--output", str(output_path)])
            self.assertEqual(rc, 0)
            markdown = output_path.read_text(encoding="utf-8")
            self.assertIn("## Sources fetched", markdown)
            self.assertIn("google_news_rss: operational", markdown)
            self.assertIn("finnhub: operational", markdown)
            self.assertIn("[Headline](https://news.example/headline)", markdown)
            self.assertIn("[Filing](https://finnhub.example/filing)", markdown)

    def test_dev_acquire_news_offline_handles_empty_cache_honestly(self):
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "news_acq.json"
            cmd = [sys.executable, "scripts/dev.py", "acquire-news", "--ticker", "ACME", "--cache-dir", tmp, "--offline", "--source", "gdelt", "--out", str(out_path)]
            completed = subprocess.run(cmd, cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, check=False)
            self.assertEqual(completed.returncode, 2, completed.stderr[-500:])
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["mode"], "ACQUIRE_CACHE_ONLY")
            self.assertEqual(payload["ai_calls"], 0)
            self.assertTrue(payload["offline_cache_miss"])
            statuses = [row["status"] for row in payload["source_acquisition"]["results"]]
            self.assertTrue(statuses)
            self.assertNotIn("operational", statuses)


if __name__ == "__main__":
    unittest.main()
