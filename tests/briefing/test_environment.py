"""Offline tests for briefing environment (synthetic fixtures only)."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from invest.briefing.environment import build_environment, summarize_environment


def _report(**overrides):
    report = {
        "status": "ok_with_stale",
        "source": "production_live",
        "as_of": "2026-12-26T19:20:00+00:00",
        "regional_conditions": {
            "us": {
                "macro": {
                    "headline_cpi_yoy": {"value": 3.0, "date": "2026-11-01", "previous_value": 3.4, "previous_date": "2026-10-01"},
                    "core_cpi_yoy": {"value": 2.8, "date": "2026-11-01", "previous_value": 2.9, "previous_date": "2026-10-01"},
                    "unemployment_rate": {"value": 4.2, "date": "2026-11-01", "previous_value": 4.0, "previous_date": "2026-10-01"},
                    "industrial_production_yoy": {"value": -1.2, "date": "2026-11-01", "previous_value": 0.9, "previous_date": "2026-10-01"},
                    "consumer_sentiment": {"value": 72.0, "date": "2026-11-01", "previous_value": 74.0, "previous_date": "2026-10-01"},
                    "slope_10y_2y": {"value": -0.2, "date": "2026-12-24", "previous_value": 0.1, "previous_date": "2026-11-24"},
                    "hy_oas": {"value": 4.1, "date": "2026-12-24", "previous_value": 3.5, "previous_date": "2026-11-24"},
                },
                "market_risk": {
                    "region": "us",
                    "proxies": {"SPY.US": {"status": "available", "observation_date": "2026-12-24", "returns_usd_proxy": {"6m": 0.08}}},
                    "basket_equal_weight_6m_usd_proxy_return": 0.08,
                    "valid_proxy_count": 1,
                    "proxy_count": 1,
                },
            },
            "europe": {"macro": {"policy_rate": {"value": 2.0, "date": "2026-12-18", "previous_value": 2.0, "previous_date": "2026-10-18"}}, "market_risk": None},
            "global": {
                "macro": {
                    "brent_oil": {"value": 86.64, "date": "2026-12-22", "series_id": "DCOILWTICO"},
                    "curve_10y_2y": {"value": -0.2, "date": "2026-12-24"},
                },
                "market_risk": None,
            },
        },
        "sector_conditions": {
            "as_of": "2026-12-26T19:20:00Z",
            "observation_date": "2026-12-24",
            "sectors": [
                {
                    "sector_id": "energy",
                    "sector": "Energy",
                    "proxy_etf": "XLE",
                    "classification": "contracting",
                    "operating_cycle_view": {
                        "classification": "contraction",
                        "improving_count": 0,
                        "deteriorating_count": 2,
                        "level_score": 0.3,
                        "momentum_score": 0.25,
                        "indicators": [
                            {"status": "available", "series_id": "IPG211S111", "label": "Oil and gas extraction", "latest": -2.0, "date": "2026-11-01", "direction": "deteriorating", "unit": "% yoy"},
                            {"status": "available", "series_id": "DCOILWTICO", "label": "WTI", "latest": 80.0, "date": "2026-11-01", "direction": "deteriorating", "unit": "USD/bbl"},
                        ],
                    },
                    "market_price_view": {"observation_date": "2026-12-24", "relative_returns_vs_spy": {"6m": 0.18}, "returns_usd_proxy": {"6m": 0.2}},
                    "valuation_view": {"status": "insufficient_evidence"},
                },
                {
                    "sector_id": "technology",
                    "sector": "Technology",
                    "proxy_etf": "XLK",
                    "operating_cycle_view": {"classification": "insufficient_evidence", "indicators": []},
                    "market_price_view": {"observation_date": "2026-12-24", "relative_returns_vs_spy": {"6m": -0.22}},
                    "valuation_view": {"status": "insufficient_evidence"},
                },
            ],
            "market_summary": {"breadth_above_200d": 0.45},
        },
        "series_freshness": {"CPIAUCSL": "fresh"},
        "series_cadence_days": {"CPIAUCSL": 31.0},
        "missing_series": ["NFCI"],
        "stale_series": [],
    }
    report.update(overrides)
    return report


POSITIONS = [
    {"issuer_id": "OILCO", "ticker": "OILCO", "name": "Oil Co", "sector": "Energy", "nav_weight": 0.1, "country": "United States", "industry": "Oil & Gas", "products": ["crude oil"]},
    {"issuer_id": "ADBE", "ticker": "ADBE", "name": "Adobe", "nav_weight": 0.08},
]


class EnvironmentTest(unittest.TestCase):
    """Environment builder behavior."""

    def test_missing_report_is_unavailable_not_neutral(self):
        """No supplied/cached conditions means explicit unavailable everywhere."""
        env = build_environment(as_of="2026-12-27", offline=True)
        self.assertEqual(env["status"], "unavailable")
        self.assertEqual(env["indicator_band_policy"]["probability_basis"], "indicator_band_not_probability")
        for region in ("us", "europe", "asia"):
            self.assertIn(region, env["regions"])
            self.assertEqual(env["regions"][region]["status"], "unavailable")
            for ind in env["regions"][region]["indicators"]:
                self.assertIsNone(ind["value"])
                self.assertEqual(ind["status"], "unavailable")
        self.assertTrue(any("demonstration" in note or "unavailable rather than neutral" in note for note in env["missing_evidence"]))
        summary = summarize_environment(env)
        self.assertEqual(summary["label"], "uncertain")
        self.assertEqual(summary["liquidity_hint"], "unknown")

    def test_stale_series_and_old_report_labelled_stale(self):
        """Old observation dates and an old report are stale vs the cutoff, never current."""
        report = _report()
        report["as_of"] = "2026-06-01T00:00:00+00:00"
        report["regional_conditions"]["us"]["macro"]["headline_cpi_yoy"] = {"value": 5.0, "date": "2026-01-01", "previous_value": 5.2, "previous_date": "2025-12-01"}
        env = build_environment(conditions_report=report, as_of="2026-12-27", offline=True)
        cpi = next(i for i in env["regions"]["us"]["indicators"] if i["key"] == "headline_cpi_yoy")
        self.assertIn(cpi["freshness"], ("stale", "very_stale"))
        self.assertTrue(cpi["stale"])
        self.assertTrue(env["freshness"]["report_older_than_cutoff"])
        self.assertIn("NFCI", env["freshness"]["missing_series_supplied"])

    def test_contradictions_and_indicator_bands_not_probabilities(self):
        """Disinflation + weakening activity + widening spreads vs rallying equities contradict."""
        env = build_environment(conditions_report=_report(), as_of="2026-12-27", offline=True, portfolio_positions=POSITIONS)
        ids = {c["id"] for c in env["contradictions"]}
        self.assertIn("disinflation_with_weakening_activity_us", ids)
        self.assertIn("credit_spreads_widening_while_equities_rally", ids)
        self.assertEqual(env["indicator_band_policy"]["probability_basis"], "indicator_band_not_probability")
        curve = next(i for i in env["regions"]["us"]["indicators"] if i["key"] == "slope_10y_2y")
        self.assertEqual(curve["band"], "inverted_observable")
        self.assertEqual(curve["probability_basis"], "indicator_band_not_probability")

        # No field anywhere may present a calibrated probability number.
        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key in ("recession_probability", "crash_probability", "probability"):
                        self.fail(f"unexpected probability field {key}")
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(env)

    def test_sector_operating_price_separation_and_holdings(self):
        """Strong price with contracting operations is not expansion; weak price alone is not opportunity."""
        env = build_environment(conditions_report=_report(), as_of="2026-12-27", offline=True, portfolio_positions=POSITIONS)
        energy = next(s for s in env["sector_cycles"] if s["sector_id"] == "energy")
        self.assertEqual(energy["classification"], "contracting")
        self.assertNotIn("expanding", energy["labels"])
        self.assertTrue(any("NOT labeled improving fundamentals" in r for r in energy["separation_reasons"]))
        self.assertEqual(energy["operating_cycle"]["classification"], "contraction")
        self.assertEqual(energy["market_price_label"], "strong_relative_price")
        self.assertTrue(energy["affected_holdings"])
        self.assertEqual(energy["affected_holdings"][0]["ticker"], "OILCO")
        tech = next(s for s in env["sector_cycles"] if s["sector_id"] == "technology")
        self.assertEqual(tech["classification"], "insufficient_evidence")
        self.assertNotIn("potential_early_recovery", tech["labels"])
        self.assertTrue(any("NOT labeled a cyclical opportunity" in r for r in tech["separation_reasons"]))
        # Curated lookup maps ADBE to Technology with medium confidence.
        self.assertTrue(any(h["ticker"] == "ADBE" for h in tech["affected_holdings"]))

    def test_geopolitical_rumor_proposal_enacted_unresolved(self):
        """Rumor/proposal are not established facts; enacted geo overlap without product scope stays unresolved."""
        events = [
            {
                "canonical_event_id": "EVT_RUMOR",
                "title": "Tariff rumored for chips",
                "summary": "Unverified tariff rumor",
                "event_category": "tariff",
                "lifecycle_status": "rumored",
                "discovery_only": True,
                "accessible": False,
                "jurisdictions": ["US"],
                "claims": [
                    {
                        "claim_id": "C1",
                        "title": "Tariff rumored",
                        "summary": "rumor",
                        "source_id": "google_news_rss",
                        "accessible": False,
                        "discovery_only": True,
                        "published_at": "2026-12-20T00:00:00Z",
                    }
                ],
            },
            {
                "canonical_event_id": "EVT_PROP",
                "title": "Proposed export control expansion",
                "summary": "Proposal published for comment",
                "event_category": "export_control",
                "lifecycle_status": "proposed",
                "jurisdictions": ["US"],
                "claims": [
                    {
                        "claim_id": "C2",
                        "title": "Proposal",
                        "summary": "proposed rule",
                        "source_id": "google_news_rss",
                        "accessible": True,
                        "discovery_only": False,
                        "published_at": "2026-12-21T00:00:00Z",
                    }
                ],
            },
            {
                "canonical_event_id": "EVT_ENACT",
                "title": "Export control enacted",
                "summary": "Restriction formally adopted",
                "event_category": "export_control",
                "lifecycle_status": "enacted",
                "effective_date": "2027-01-15",
                "jurisdictions": ["US", "CN"],
                "entities": ["OILCO"],
                "claims": [
                    {
                        "claim_id": "C3",
                        "title": "Enacted",
                        "summary": "enacted restriction",
                        "source_id": "google_news_rss",
                        "accessible": True,
                        "discovery_only": False,
                        "published_at": "2026-12-22T00:00:00Z",
                    }
                ],
            },
        ]
        env = build_environment(conditions_report=_report(), as_of="2026-12-27", offline=True, portfolio_positions=POSITIONS, events=events)
        by_id = {item["event_id"]: item for item in env["geopolitical_regulatory"]["items"]}
        self.assertEqual(by_id["EVT_RUMOR"]["lifecycle_label"], "rumor_or_unverified_report")
        self.assertFalse(by_id["EVT_RUMOR"]["established_fact"])
        self.assertEqual(by_id["EVT_PROP"]["lifecycle_label"], "proposal_not_enacted")
        self.assertFalse(by_id["EVT_PROP"]["established_fact"])
        enacted = by_id["EVT_ENACT"]
        self.assertEqual(enacted["implementation_date"], "2027-01-15")
        self.assertFalse(enacted["established_fact"])  # single-source news is not primary verification
        oil_holdings = [h for h in enacted["affected_holdings"] if h["ticker"] == "OILCO"]
        self.assertTrue(oil_holdings)
        self.assertEqual(oil_holdings[0]["applicability"], "unresolved")
        self.assertFalse(oil_holdings[0]["company_specific_applicability_verified"])

    def test_changes_vs_previous_and_summary(self):
        """Change statuses use the contract vocabulary and summary hints carry reasons."""
        first = build_environment(conditions_report=_report(), as_of="2026-12-27", offline=True, portfolio_positions=POSITIONS)
        changed = _report()
        changed["regional_conditions"]["us"]["macro"]["unemployment_rate"] = {"value": 4.9, "date": "2026-12-01", "previous_value": 4.2, "previous_date": "2026-11-01"}
        second = build_environment(conditions_report=changed, as_of="2026-12-28", offline=True, portfolio_positions=POSITIONS, previous_environment=first)
        statuses = {item["indicator_id"]: item["status"] for item in second["changes"]["items"]}
        self.assertEqual(statuses["us.unemployment_rate"], "deteriorated")
        self.assertIn("us.unemployment_rate", {m["indicator_id"] for m in second["changes"]["material_changes"]})
        summary = summarize_environment(second)
        self.assertIn(summary["label"], ("slowing", "contracting", "uncertain", "stable"))
        self.assertTrue(summary["reasons"])
        self.assertEqual(summary["probability_basis"], "indicator_band_not_probability")

    def test_refresh_suppressed_offline_and_live_wiring_mocked(self):
        """Offline suppresses refresh; live refresh calls the production builder (mocked, no network)."""
        suppressed = build_environment(as_of="2026-12-27", offline=True, refresh=True)
        self.assertEqual(suppressed["status"], "unavailable")
        self.assertTrue(any("suppressed" in note for note in suppressed["missing_evidence"]))
        with patch("invest.briefing.environment.build_production_conditions", return_value=_report()) as mocked:
            env = build_environment(as_of="2026-12-27", offline=False, refresh=True, http=object(), fred_api_key="test-key")
        mocked.assert_called_once()
        self.assertEqual(env["source_detail"]["kind"], "live_refresh")


if __name__ == "__main__":
    unittest.main()
