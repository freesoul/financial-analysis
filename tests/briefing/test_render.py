"""Rendering tests for the Milestone 7.6 daily briefing (offline, synthetic reports)."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from invest.briefing.contracts import BRIEFING_SCHEMA, make_development
from invest.briefing.render import (
    MAX_ATTENTION_ITEMS,
    export_xlsx,
    public_report,
    render_detailed_markdown,
    render_executive_markdown,
    render_executive_text,
    render_metrics_text,
    render_report_json,
)

OBSERVED = "2026-12-27T07:00:00Z"
PRIVATE_MARKERS = ("200,000.00", "200000", "U9876543", "21,000.00", "15,123.45", "60,000.00")


def _dev(**kwargs) -> dict:
    return make_development(observed_at=OBSERVED, **kwargs)


def rich_developments() -> list[dict]:
    """Four developments in attention order (critical regulatory first, price noise last)."""
    return [
        _dev(
            category="regulatory",
            title="EU export-control ruling restricts DUV servicing in China",
            what_happened="The EU Council adopted servicing restrictions on installed DUV systems in China effective 2027-03-01.",
            status="newly_published",
            priority="critical",
            issuer_id="ASML",
            ticker="ASML",
            issuer_name="ASML Holding",
            available_at="2026-12-26T16:00:00Z",
            source={"provider": "EUR-Lex", "title": "Council Regulation 2026/2231", "url": "https://eur-lex.europa.eu/example"},
            previous_expectation="Servicing of installed base exempt from export controls.",
            what_changed="Servicing exemption removed for China installed base.",
            financial_significance="Installed-base servicing revenue at risk; China share undisclosed.",
            thesis_implication="Installed-base annuity pillar under pressure.",
            confidence="medium",
            uncertainty="Revenue share of China servicing not disclosed.",
            monitor_next=["ASML statement", "Appeal filing deadline 2026-12-28"],
            dedup_group="EU_DUV_SERVICING",
            evidence_basis="qualitative_only",
            portfolio_exposure={"weight": 0.30, "concentrated": True},
            materiality={"level": "critical", "material": True, "reasons": ["material_unquantifiable_regulatory"]},
        ),
        _dev(
            category="earnings",
            title="Azure capacity constraints lower Q2 guidance",
            what_happened="Microsoft cut Q2 FY27 Azure growth guidance to 28-29% from 31-32%.",
            status="revised",
            priority="high",
            issuer_id="MSFT",
            ticker="MSFT",
            issuer_name="Microsoft",
            available_at="2026-12-23T21:30:00Z",
            source={"provider": "SEC EDGAR", "title": "8-K 2026-12-23"},
            previous_expectation="Azure growth 31-32%.",
            what_changed="Guidance lowered by 3 points on capacity, not demand.",
            financial_significance="FY27 revenue estimate -1.1%; valuation gap still +15%.",
            thesis_implication="Thesis intact; timing of capacity relief is the key variable.",
            confidence="high",
            evidence_basis="verified_numeric",
            dedup_group="MSFT_Q2_GUIDE",
            portfolio_exposure={"weight": 0.25},
        ),
        _dev(
            category="macro",
            title="USD strength revises KO FX headwind",
            what_happened="EUR/USD fell 2.4% over the week.",
            status="deteriorated",
            priority="medium",
            issuer_id="KO",
            ticker="KO",
            issuer_name="Coca-Cola",
            available_at="2026-12-24T17:00:00Z",
            financial_significance="FY27 EPS FX headwind widens from -2% to -3% (company sensitivity).",
            thesis_implication="No thesis change.",
            evidence_basis="evidence_based_estimated",
            dedup_group="FX_USD_WEEK52",
            portfolio_exposure={"weight": 0.20},
        ),
        _dev(
            category="price_move",
            title="VICI fell 1.2% with REIT sector",
            what_happened="Sector-wide move on higher long rates.",
            status="newly_observed",
            priority="informational",
            issuer_id="VICI",
            ticker="VICI",
            issuer_name="VICI Properties",
            available_at="2026-12-24T21:00:00Z",
            financial_significance="No company-specific information.",
            dedup_group="VICI_PRICE",
            portfolio_exposure={"weight": 0.15},
        ),
    ]


def rich_report() -> dict:
    """A complete, internally consistent private briefing report."""
    return {
        "schema": BRIEFING_SCHEMA,
        "briefing_id": "BRF_20261227_morning",
        "content_fingerprint": "f" * 16,
        "generated_at_utc": "2026-12-27T07:00:00Z",
        "as_of": "2026-12-27",
        "information_cutoff": "2026-12-27T06:55:00Z",
        "session": {
            "local_time": "2026-12-27T08:00:00+01:00",
            "date": "2026-12-27",
            "timezone": "Europe/Luxembourg",
            "session": "morning",
            "label": "Morning briefing",
            "market_state": "weekend",
        },
        "mode": {"offline": True, "depth": "standard", "plan_only": False},
        "baseline": {"is_baseline": False, "comparison_cutoff": "2026-12-20T07:00:00Z", "previous_briefing_id": "BRF_20261220_morning"},
        "portfolio": {
            "snapshot": {"snapshot_id": "SNAP_20261226", "as_of": "2026-12-26T16:30:00Z", "age_hours": 14.5},
            "account_id": "U9876543",
            "nav_eur": 200000.0,
            "cash_eur": 20000.0,
            "cash_weight": 0.10,
            "reconciliation": {"status": "reconciled", "summary": "Positions match broker statement"},
            "changes": [{"ticker": "MSFT", "name": "Microsoft", "from_weight": 0.26, "to_weight": 0.25, "reason": "price move"}],
            "concentration": {"threshold": 0.25, "warnings": ["ASML 30.0% exceeds 25% single-name limit"]},
            "positions": [
                {
                    "ticker": "ASML",
                    "name": "ASML Holding",
                    "weight": 0.30,
                    "quantity": 80,
                    "price": 750.0,
                    "market_value_eur": 60000.0,
                    "sector": "Semiconductors",
                    "country": "NL",
                    "currency": "EUR",
                    "lots": [{"quantity": 50, "cost_basis_eur": 21000.0}, {"quantity": 30, "cost_basis_eur": 15123.45}],
                },
                {"ticker": "MSFT", "name": "Microsoft", "weight": 0.25, "quantity": 125, "price": 400.0, "market_value_eur": 50000.0, "sector": "Software", "country": "US", "currency": "USD"},
                {"ticker": "KO", "name": "Coca-Cola", "weight": 0.20, "quantity": 640, "price": 62.5, "market_value_eur": 40000.0, "sector": "Staples", "country": "US", "currency": "USD"},
                {"ticker": "VICI", "name": "VICI Properties", "weight": 0.15, "quantity": 1000, "price": 30.0, "market_value_eur": 30000.0, "sector": "REIT", "country": "US", "currency": "USD"},
            ],
            "exposures": {"sector": [{"key": "Semiconductors", "weight": 0.30}, {"key": "Software", "weight": 0.25}], "currency": [{"key": "USD", "weight": 0.60}, {"key": "EUR", "weight": 0.40}]},
        },
        "environment": {
            "assessment": "Late-cycle slowdown: euro-area PMI contracting, US labour market cooling.",
            "liquidity": {"status": "adequate", "summary": "Cash 10% of portfolio; no leverage"},
            "regions": [
                {
                    "region": "Euro area",
                    "indicators": [{"name": "Manufacturing PMI", "current": 47.1, "previous": 47.8, "date": "2026-12-16", "freshness": "fresh", "implication": "Contraction deepening"}],
                    "contradictions": ["Services PMI improved while manufacturing contracted"],
                    "missing": ["ECB December minutes not yet published"],
                }
            ],
            "sectors": [{"sector": "Semiconductors", "fundamentals": "Order intake stable", "market_price": "-6% over 1 month", "assessment": "Price falling faster than fundamentals"}],
            "events": [{"title": "EU export-control ruling", "lifecycle": "adopted", "verification": "verified", "transmission": {"channel": "revenue", "issuers": ["ASML"]}}],
            "sources": [{"provider": "Eurostat", "title": "PMI flash", "available_at": "2026-12-16"}],
        },
        "developments": rich_developments(),
        "theses": [
            {"ticker": "ASML", "issuer_name": "ASML Holding", "previous_state": "unchanged", "state": "under_pressure", "reason": "China servicing restriction", "confidence": "medium"},
            {"ticker": "MSFT", "issuer_name": "Microsoft", "previous_state": "strengthened", "state": "unchanged", "reason": "Capacity-driven guidance cut", "confidence": "high"},
        ],
        "valuation_attribution": [
            {
                "ticker": "MSFT",
                "issuer_name": "Microsoft",
                "status": "authoritative",
                "price": 400.0,
                "price_as_of": "2026-12-24T21:00:00Z",
                "intrinsic_value": 460.0,
                "valuation_gap": 0.15,
                "price_change": -0.04,
                "value_change": -0.011,
                "components": [
                    {"name": "rates", "value": -0.015, "shock_id": "SHK_RATES_DEC", "exposure_direction": "adverse"},
                    {"name": "guidance", "value": -0.02},
                ],
                "interactions": {"rates_x_guidance": -0.002},
                "residual": -0.003,
                "total": -0.04,
                "expected_return": {"convergence": 0.03},
            },
            {
                "ticker": "KO",
                "issuer_name": "Coca-Cola",
                "status": "authoritative",
                "price": 62.5,
                "price_as_of": "2026-12-24T21:00:00Z",
                "intrinsic_value": 60.0,
                "valuation_gap": -0.04,
                "price_change": 0.005,
                "components": [{"name": "rates", "value": 0.004, "shock_id": "SHK_RATES_DEC", "exposure_direction": "beneficial"}],
                "residual": 0.001,
                "total": 0.005,
            },
            {"ticker": "VICI", "issuer_name": "VICI Properties", "status": "withheld", "withheld_reasons": ["REIT valuation template refused"], "price": 30.0, "price_as_of": "2026-12-24T21:00:00Z"},
        ],
        "risk": {
            "assessment": {"level": "elevated", "summary": "Semiconductor concentration with new unquantified regulatory exposure"},
            "changes": [{"title": "ASML China servicing restriction", "status": "new", "summary": "30% of portfolio exposed; size unquantified"}],
            "stress": [{"scenario": "Semiconductor export shock", "portfolio_impact": -0.085, "basis": "conditional_scenario"}],
            "unquantifiable": [{"title": "EU DUV servicing restriction", "description": "Revenue share undisclosed", "materiality": "material"}],
            "contributions": [{"ticker": "ASML", "contribution": 0.42}, {"ticker": "MSFT", "contribution": 0.28}, {"ticker": "KO", "contribution": 0.15}, {"ticker": "VICI", "contribution": 0.15}],
        },
        "opportunities": [
            {
                "ticker": "MSFT",
                "issuer_name": "Microsoft",
                "kind": "existing",
                "summary": "Guidance cut is capacity-driven; authoritative value 460 vs price 400",
                "evidence": ["8-K 2026-12-23 guidance", "Authoritative DCF (frozen 2026-12-20)"],
                "key_uncertainties": ["Timing of data-centre capacity relief"],
                "valuation_status": "authoritative",
                "price": 400.0,
                "intrinsic_value": 460.0,
                "valuation_gap": 0.15,
            },
            {
                "ticker": "VICI",
                "issuer_name": "VICI Properties",
                "kind": "watchlist",
                "summary": "Dividend coverage 1.3x after sector sell-off",
                "evidence": ["Q3 2026 10-Q AFFO coverage"],
                "key_uncertainties": ["No authoritative REIT valuation"],
                "valuation_status": "diagnostic_only",
            },
        ],
        "decisions": {
            "state": "review_deteriorating_position",
            "summary": "Review ASML exposure once China servicing revenue share is quantified.",
            "research_adequacy": "adequate",
            "items": [{"ticker": "ASML", "state": "review_deteriorating_position", "classification": "actionable", "rationale": "Quantify China servicing revenue share"}],
            "conditional": [{"ticker": "MSFT", "state": "investigate_increase", "condition": "If Q2 call confirms H2 capacity relief"}],
            "withheld": [{"ticker": "VICI", "state": "inadequate_research", "rationale": "REIT valuation template refused"}],
            "alternatives": [{"alternative": "Maintain all positions", "state": "maintain_current_positions", "rationale": "Default while ASML exposure is sized"}],
        },
        "upcoming_events": {
            "next_24h": [{"date": "2026-12-28", "ticker": "ASML", "title": "EU appeal filing deadline"}],
            "next_7d": [{"date": "2027-01-02", "title": "US ISM manufacturing"}],
            "next_30d": [{"date": "2027-01-20", "ticker": "MSFT", "title": "Q2 FY27 earnings"}],
        },
        "research_priorities": [
            {"rank": 1, "ticker": "ASML", "question": "What share of revenue is China DUV servicing?", "reason": "Sizes the regulatory exposure", "bound": "10-K segment note, 2 AI calls max"}
        ],
        "data_freshness": {
            "broker_snapshot_age_hours": 14.5,
            "prices": {"status": "closing", "basis": "previous close", "as_of": "2026-12-24T21:00:00Z", "is_live": False},
            "items": [
                {"component": "macro_conditions", "status": "fresh", "as_of": "2026-12-26"},
                {"component": "sector_conditions", "status": "stale", "as_of": "2026-12-19", "age_hours": 180},
                {"component": "event_registry", "status": "unavailable", "note": "provider quota"},
            ],
            "research_confidence": {"level": "medium", "summary": "3 of 4 holdings researched within 30 days"},
        },
        "missing_information": ["ASML China servicing revenue share undisclosed"],
        "limitations": ["Prices are previous closing prices; no live quotes.", "Event registry unavailable this run."],
        "metrics": {
            "elapsed_seconds": 3.2,
            "broker_snapshot_age_hours": 14.5,
            "provider_requests": 0,
            "cached_responses": 42,
            "ai_calls": 0,
            "estimated_cost_eur": 0.0,
            "companies_refreshed": 1,
            "companies_reused": 3,
            "material_changes": 3,
            "outstanding_research_gaps": 1,
        },
        "state": {"state_id": "STATE_1"},
    }


def quiet_report() -> dict:
    """A quiet-day report: only informational items, no opportunities."""
    report = rich_report()
    report["developments"] = [rich_developments()[-1]]
    report["opportunities"] = []
    report["risk"] = {"assessment": "unchanged", "changes": []}
    report["metrics"]["material_changes"] = 0
    report["quiet_day"] = True
    report["portfolio"]["changes"] = []
    return report


def baseline_report() -> dict:
    """First-briefing report: baseline without a previous briefing."""
    report = rich_report()
    report["baseline"] = {"is_baseline": True, "comparison_cutoff": "2026-12-20T07:00:00Z", "reason": "no previous state"}
    report["portfolio"]["changes"] = []
    return report


def _section(text: str, title: str, following: str) -> str:
    return text.split(title, 1)[1].split(following, 1)[0]


class ExecutiveTextTests(unittest.TestCase):
    """Executive terminal briefing: order, budget, prominence, honesty and privacy."""

    def setUp(self):
        self.report = rich_report()
        self.text = render_executive_text(self.report)

    def test_header_and_section_order(self):
        self.assertIn("2026-12-27 | Morning briefing | Europe/Luxembourg", self.text)
        order = [
            "EXECUTIVE ASSESSMENT",
            "WHAT DESERVES ATTENTION",
            "PORTFOLIO IMPLICATIONS",
            "OPPORTUNITIES",
            "RISKS",
            "UPCOMING EVENTS",
            "RESEARCH PRIORITIES",
            "DECISION ASSESSMENT",
            "DATA FRESHNESS & LIMITATIONS",
        ]
        positions = [self.text.index(title) for title in order]
        self.assertEqual(positions, sorted(positions))
        for label in ("Portfolio risk: elevated", "Economic environment: Late-cycle", "Liquidity: adequate", "Research confidence: medium"):
            self.assertIn(label, self.text)

    def test_two_minute_budget(self):
        self.assertLess(len(self.text.split()), 650)
        self.assertLess(len(self.text.splitlines()), 120)

    def test_urgent_critical_unquantified_regulatory_is_prominent(self):
        urgent = self.text.index("URGENT: 1 critical development")
        self.assertLess(urgent, self.text.index("WHAT DESERVES ATTENTION"))
        attention = _section(self.text, "WHAT DESERVES ATTENTION", "PORTFOLIO IMPLICATIONS")
        first_row = next(line for line in attention.splitlines() if line.strip().startswith(("CRITICAL", "High", "Medium")))
        self.assertIn("CRITICAL", first_row)
        self.assertIn("ASML", first_row)
        self.assertIn("not quantifiable", attention.replace("\n", " ").replace("  ", " "))

    def test_informational_noise_filtered_from_attention(self):
        attention = _section(self.text, "WHAT DESERVES ATTENTION", "PORTFOLIO IMPLICATIONS")
        self.assertNotIn("VICI fell", attention)
        self.assertIn("1 lower-priority item(s) filtered", attention)

    def test_development_cap(self):
        report = rich_report()
        report["developments"] = [
            _dev(category="earnings", title=f"Holding {index:02d} guidance revision", what_happened=f"Revision {index}", priority="high", ticker=f"T{index:02d}", financial_significance="EPS -1%")
            for index in range(15)
        ]
        text = render_executive_text(report)
        shown = sum(1 for index in range(15) if f"Holding {index:02d}" in text)
        self.assertEqual(shown, MAX_ATTENTION_ITEMS)
        self.assertIn("5 lower-priority item(s) filtered", text)

    def test_quiet_day_is_short_and_explicit(self):
        text = render_executive_text(quiet_report())
        self.assertIn("Quiet day: no material developments since 2026-12-20T07:00:00Z", text)
        self.assertIn("None justified by current evidence", text)
        self.assertIn("No material change in portfolio risk", text)
        self.assertLess(len(text.split()), len(self.text.split()))

    def test_first_briefing_baseline_wording(self):
        text = render_executive_text(baseline_report())
        self.assertIn("First briefing: this run establishes the baseline", text)
        self.assertIn("first briefing (baseline)", text)
        self.assertIn("Baseline snapshot recorded", text)

    def test_stale_and_unavailable_distinguished_never_live(self):
        freshness = self.text.split("DATA FRESHNESS & LIMITATIONS", 1)[1]
        self.assertIn("previous close as of 2026-12-24T21:00:00Z; not live", freshness)
        self.assertIn("Stale: sector conditions (as of 2026-12-19)", freshness)
        self.assertIn("Unavailable: event registry", freshness)
        self.assertIn("Broker snapshot age: 14.5 h", freshness)
        self.assertNotIn("live quotes as of", self.text)

    def test_decisions_distinguish_actionable_conditional_withheld(self):
        decisions = _section(self.text, "DECISION ASSESSMENT", "DATA FRESHNESS")
        self.assertIn("Actionable: ASML", decisions)
        self.assertIn("Conditional: MSFT", decisions)
        self.assertIn("Withheld: VICI", decisions)
        self.assertIn("No trades are generated", decisions)

    def test_withheld_valuation_opportunity_marked_diagnostic(self):
        opportunities = _section(self.text, "OPPORTUNITIES", "RISKS")
        self.assertIn("VICI", opportunities)
        self.assertIn("diagnostic only, not an allocation basis", opportunities.replace("\n    ", " "))

    def test_private_amounts_absent_by_default_and_present_on_request(self):
        for marker in PRIVATE_MARKERS:
            self.assertNotIn(marker, self.text)
        private = render_executive_text(self.report, include_private=True)
        self.assertIn("NAV 200,000.00 EUR", private)
        self.assertIn("cash 20,000.00 EUR", private)
        self.assertIn("30.0%", self.text)


class MarkdownAndJsonTests(unittest.TestCase):
    """Markdown/JSON renderings and the public sanitizer."""

    def test_executive_markdown_structure_and_privacy(self):
        markdown = render_executive_markdown(rich_report())
        self.assertTrue(markdown.startswith("# Daily Investment Briefing\n"))
        self.assertIn("**2026-12-27 | Morning briefing | Europe/Luxembourg**", markdown)
        self.assertIn("| Priority | Company | Development | Implication |", markdown)
        for title in ("## Executive assessment", "## What deserves attention", "## Decision assessment", "## Data freshness & limitations"):
            self.assertIn(title, markdown)
        for marker in PRIVATE_MARKERS:
            self.assertNotIn(marker, markdown)

    def test_detailed_markdown_sections(self):
        detailed = render_detailed_markdown(rich_report())
        for title in (
            "## Macro & economic indicators",
            "## Sector conditions",
            "## Verified news & events",
            "## Companies & developments",
            "## Thesis evolution",
            "## Valuation attribution",
            "## Portfolio exposures & reconciliation",
            "## Risk & stress",
            "## Opportunity analysis",
            "## Decision alternatives",
            "## Research coverage & priorities",
            "## Evidence sources",
            "## Missing information",
            "## Methodology & limitations",
            "## Metrics, costs & freshness",
        ):
            self.assertIn(title, detailed)
        self.assertIn("<details>", detailed)
        for field_label in ("What happened", "Available at", "Source", "Previous expectation", "What changed", "Financial significance", "Thesis implication", "Confidence", "Monitor next"):
            self.assertIn(f"| {field_label} |", detailed)
        self.assertIn("VICI Properties (VICI): diagnostic only, not an allocation basis — REIT valuation template refused", detailed)
        self.assertIn("Services PMI improved", detailed)
        self.assertIn("NAV 200,000.00 EUR", detailed)
        public = render_detailed_markdown(rich_report(), include_private=False)
        for marker in PRIVATE_MARKERS:
            self.assertNotIn(marker, public)

    def test_json_is_deterministic_and_public_sanitized(self):
        report = rich_report()
        reordered = dict(reversed(list(report.items())))
        self.assertEqual(render_report_json(report), render_report_json(reordered))
        self.assertEqual(json.loads(render_report_json(report)), report)
        public = render_report_json(report, public=True)
        for marker in PRIVATE_MARKERS:
            self.assertNotIn(marker, public)
        self.assertTrue(json.loads(public)["privacy"]["public_sanitized"])

    def test_public_report_strips_private_keys_without_mutation(self):
        report = rich_report()
        report["portfolio"]["_private"] = {"broker": "IBKR"}
        original = copy.deepcopy(report)
        public = public_report(report)
        self.assertEqual(report, original)
        portfolio = public["portfolio"]
        for key in ("account_id", "nav_eur", "cash_eur", "_private"):
            self.assertNotIn(key, portfolio)
        position = portfolio["positions"][0]
        self.assertNotIn("quantity", position)
        self.assertNotIn("market_value_eur", position)
        self.assertNotIn("lots", position)
        self.assertEqual(position["weight"], 0.30)
        self.assertEqual(position["ticker"], "ASML")
        self.assertEqual(public["metrics"]["estimated_cost_eur"], 0.0)
        self.assertEqual(public["valuation_attribution"][0]["intrinsic_value"], 460.0)


class ExportAndRobustnessTests(unittest.TestCase):
    """Workbook export, partial-report tolerance and metrics summary."""

    def test_xlsx_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = export_xlsx(rich_report(), Path(tmp) / "nested" / "briefing.xlsx")
            self.assertTrue(path.is_file())
            with zipfile.ZipFile(path) as archive:
                workbook = archive.read("xl/workbook.xml").decode()
                sheets = [name for name in archive.namelist() if name.startswith("xl/worksheets/")]
                developments = archive.read("xl/worksheets/sheet2.xml").decode()
            self.assertEqual(len(sheets), 12)
            for name in ("Executive Summary", "Developments", "Valuation Attribution", "Portfolio Exposures", "Upcoming Events", "Data Freshness", "Metrics"):
                self.assertIn(name, workbook)
            self.assertIn("EU export-control ruling", developments)

    def test_partial_and_malformed_reports_do_not_crash(self):
        malformed = {
            "developments": "oops",
            "portfolio": [],
            "risk": None,
            "session": "x",
            "decisions": {"state": None, "items": ["bad"]},
            "data_freshness": {"prices": {"status": None}, "items": [None, {"status": "stale"}]},
            "metrics": {"elapsed_seconds": "abc", "broker_snapshot_age_hours": "n/a"},
            "valuation_attribution": [{"components": {"rates": "x"}, "total": None}],
            "upcoming_events": {"next_24h": "soon"},
        }
        for report in ({}, malformed, {"schema": BRIEFING_SCHEMA}):
            text = render_executive_text(report)
            self.assertIn("unavailable", text)
            render_executive_markdown(report)
            render_detailed_markdown(report)
            render_report_json(report, public=True)
            with tempfile.TemporaryDirectory() as tmp:
                export_xlsx(report, Path(tmp) / "b.xlsx")
        self.assertIn("Portfolio snapshot unavailable", render_executive_text({}))
        self.assertIn("Decision support unavailable; no action is implied", render_executive_text({}))

    def test_metrics_text(self):
        text = render_metrics_text(rich_report()["metrics"])
        for expected in ("Elapsed", "3.2 s", "Broker snapshot age", "14.5 h", "Cached responses", "42", "Estimated cost", "0.00 EUR", "Material changes detected", "Outstanding research gaps"):
            self.assertIn(expected, text)
        self.assertEqual(render_metrics_text({}), "Execution metrics unavailable.\n")
        self.assertIn("2.0 days", render_metrics_text({"broker_snapshot_age_days": 2.0}))


if __name__ == "__main__":
    unittest.main()
