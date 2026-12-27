"""Offline tests for briefing upcoming events (synthetic fixtures only)."""

from __future__ import annotations

import unittest

from invest.briefing.upcoming import build_upcoming_events

AS_OF = "2026-12-27T10:00:00+01:00"
PORTFOLIO = {"positions": [{"issuer_id": "ACME", "ticker": "ACME", "nav_weight": 0.2}, {"issuer_id": "BETA", "ticker": "BETA", "nav_weight": 0.1}]}
SUMMARIES = {
    "ACME": {
        "ticker": "ACME",
        "issuer_id": "ACME",
        "thesis_assumption": "ACME revenue grows mid-single digits with stable margins",
        "next_earnings_date": "2026-12-27T18:00:00+01:00",
        "source_url": "https://example.invalid/acme/results-calendar",
        "upcoming": [
            {"title": "ACME ex-dividend date", "ex_dividend_date": "2027-01-02", "source_url": "https://example.invalid/acme/dividend"},
            {"title": "ACME bond maturity", "maturity_date": "2027-03-01", "source_url": "https://example.invalid/acme/bond"},
        ],
    },
    "BETA": {
        "ticker": "BETA",
        "issuer_id": "BETA",
        "last_earnings_date": "2026-10-01",
        "notes": [{"note": "results expected soon, date to be announced"}],
    },
}
CONDITIONS = {
    "upcoming_releases": [
        {"title": "ECB rate decision", "decision_date": "2026-12-29", "category": "central_bank_decision"},
        {"title": "CPI inflation release", "release_date": "2027-01-15", "category": "inflation_release"},
    ]
}
EVENTS = [
    {
        "canonical_event_id": "EVT_REG",
        "title": "Export control review",
        "event_category": "export_control",
        "lifecycle_status": "effective",
        "effective_date": "2026-11-01",
        "expiration_date": "2027-01-06",
        "entities": ["ACME"],
        "claims": [
            {
                "claim_id": "C1",
                "title": "Review",
                "summary": "scheduled review",
                "source_id": "s1",
                "accessible": True,
                "discovery_only": False,
                "published_at": "2026-11-01T00:00:00Z",
                "discovered_at": "2026-11-01T00:00:00Z",
            }
        ],
        "versions": [
            {
                "version_id": "V1",
                "known_at": "2026-11-01T00:00:00Z",
                "supporting_claim_ids": ["C1"],
                "lifecycle_status": "effective",
                "changed_fields": [],
                "facts": {"title": "Export control review", "event_category": "export_control", "lifecycle_status": "effective", "effective_date": "2026-11-01", "expiration_date": "2027-01-06"},
            }
        ],
    }
]


class UpcomingTest(unittest.TestCase):
    """Upcoming calendar buckets."""

    def setUp(self):
        self.result = build_upcoming_events(
            portfolio=PORTFOLIO,
            company_summaries=SUMMARIES,
            conditions=CONDITIONS,
            events=EVENTS,
            as_of=AS_OF,
        )

    def test_confirmed_24h_7d_30d_and_beyond(self):
        """Explicit dates land in the right absolute horizons."""
        b = self.result["buckets"]
        self.assertTrue(any(e["category"] == "earnings" and e["date_type"] == "confirmed" for e in b["next_24_hours"]))
        self.assertTrue(any(e["category"] == "dividend" for e in b["next_7_days"]))
        self.assertTrue(any(e["category"] == "central_bank_decision" for e in b["next_7_days"]))
        self.assertTrue(any(e["category"] == "inflation_release" for e in b["next_30_days"]))
        self.assertTrue(any(e["category"] == "debt_maturity" for e in b["beyond"]))
        self.assertTrue(any(e["title"] == "Export control review" for e in b["next_30_days"]))

    def test_estimated_cadence_and_unknown_vague(self):
        """Cadence-derived earnings are estimated; dateless items stay unknown."""
        b = self.result["buckets"]
        estimated = [e for e in b["next_7_days"] if e["date_type"] == "estimated"]
        self.assertTrue(any("BETA" in e["title"] for e in estimated))
        self.assertTrue(any(e["date_type"] == "uncertain" for e in b["unknown_date"]))
        for bucket in ("next_24_hours", "next_7_days", "next_30_days"):
            for event in b[bucket]:
                self.assertIsNotNone(event["date"])

    def test_thesis_and_surprise_fields(self):
        """Earnings event carries the supplied thesis assumption and surprise definitions, not forecasts."""
        earnings = next(e for e in self.result["buckets"]["next_24_hours"] if e["category"] == "earnings")
        self.assertIn("mid-single digits", earnings["current_thesis_assumption"])
        self.assertIn("above", earnings["positive_surprise"])
        self.assertIn("below", earnings["negative_surprise"])
        self.assertTrue(earnings["indicators_to_monitor"])

    def test_no_evidence_no_fabricated_dates(self):
        """Empty supplied evidence yields empty buckets plus explicit missing evidence."""
        result = build_upcoming_events(as_of=AS_OF)
        self.assertEqual(result["status"], "unavailable")
        for bucket in ("next_24_hours", "next_7_days", "next_30_days", "beyond", "unknown_date"):
            self.assertEqual(result["buckets"][bucket], [])
        self.assertTrue(any("no reliable dated calendar evidence" in m for m in result["missing_evidence"]))

    def test_exact_boundaries(self):
        """+24h is in 24h, +24h+1s in 7d, +7d in 7d, +30d in 30d, beyond after that."""
        conditions = {
            "releases": [
                {"title": "exactly24", "scheduled_date": "2026-12-28T10:00:00+01:00", "category": "industry_event"},
                {"title": "plus24h1s", "scheduled_date": "2026-12-28T10:00:01+01:00", "category": "industry_event"},
                {"title": "exactly7d", "scheduled_date": "2027-01-03T10:00:00+01:00", "category": "industry_event"},
                {"title": "exactly30d", "scheduled_date": "2027-01-26T10:00:00+01:00", "category": "industry_event"},
                {"title": "plus30d1s", "scheduled_date": "2027-01-26T10:00:01+01:00", "category": "industry_event"},
            ]
        }
        result = build_upcoming_events(conditions=conditions, as_of=AS_OF)
        titles = {bucket: [e["title"] for e in rows] for bucket, rows in result["buckets"].items()}
        self.assertIn("exactly24", titles["next_24_hours"])
        self.assertIn("plus24h1s", titles["next_7_days"])
        self.assertIn("exactly7d", titles["next_7_days"])
        self.assertIn("exactly30d", titles["next_30_days"])
        self.assertIn("plus30d1s", titles["beyond"])

    def test_dst_absolute_24h_boundary(self):
        """Spring-forward: 24h is absolute elapsed time, not wall-clock addition."""
        conditions = {
            "releases": [
                # 2026-03-28 12:00 CET anchor; clocks jump 2026-03-29 02:00->03:00 CEST.
                # 2026-03-29 12:30 CEST is 23.5 absolute hours later (24.5 wall hours).
                {"title": "dst event", "scheduled_date": "2026-03-29T12:30:00+02:00", "category": "industry_event"},
                {"title": "dst next day", "scheduled_date": "2026-03-29T13:30:00+02:00", "category": "industry_event"},
            ]
        }
        result = build_upcoming_events(conditions=conditions, as_of="2026-03-28T12:00:00+01:00")
        self.assertIn("dst event", [e["title"] for e in result["buckets"]["next_24_hours"]])
        self.assertIn("dst next day", [e["title"] for e in result["buckets"]["next_7_days"]])

    def test_past_event_not_in_future_buckets(self):
        """Past disclosed dates appear only in the past bucket (plus cadence estimates)."""
        summaries = {"ACME": {"ticker": "ACME", "last_earnings_date": "2026-01-01"}}
        result = build_upcoming_events(company_summaries=summaries, as_of=AS_OF)
        future = result["buckets"]["next_24_hours"] + result["buckets"]["next_7_days"] + result["buckets"]["next_30_days"]
        self.assertTrue(all(e["date"] > "2026-12-27" for e in future))


if __name__ == "__main__":
    unittest.main()
