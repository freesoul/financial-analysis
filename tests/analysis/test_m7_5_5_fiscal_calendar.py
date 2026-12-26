"""Milestone 7.5.5 WP1.2: generic 52/53-week fiscal-calendar treatment.

The Adobe exhibit disclosure attributes the ~$520m additional week to FY2027
(a 53-week year, extra week in Q1) — not to FY2026. These tests pin that
correction generically: no issuer/ticker/amount is hardcoded in production
code, reported figures are preserved, and comparable 52-week growth is shown
alongside reported growth.
"""

from __future__ import annotations

import copy
import unittest
from pathlib import Path

from invest.analysis.fiscal_calendar import (
    extract_fiscal_calendar,
    extract_fiscal_calendars,
    history_calendar_metadata,
    reported_and_comparable_growth,
)
from invest.analysis.guidance import build_structured_guidance, compare_guidance_to_forecast, summary_for_research

REPO_ROOT = Path(__file__).resolve().parents[2]
ADOBE_EXHIBIT = REPO_ROOT / ".cache" / "invest" / "events" / "53dc0cdf421663bc24f2759fafe3316c3d1d936388269bb04ff52a25f3bdc58d.body"
ADOBE_SENTENCES = (
    "FY2027 is a 53-week fiscal year, with the additional week occurring in Q1. "
    "We expect the additional week to contribute approximately $520 million to Q1 and full-year revenue compared to a typical 52-week fiscal year."
)


def _evidence(evidence_id: str, text: str, published: str = "2026-12-10") -> dict:
    return {
        "evidence_id": evidence_id,
        "kind": "earnings_release_excerpt",
        "company_id": "test_co",
        "text": text,
        "published_at": published,
        "available_at": f"{published}T20:00:00Z",
        "source_url": f"https://sec.gov/{evidence_id}",
    }


def _analysis(evidence: list[dict], *, history: list[dict] | None = None) -> dict:
    return {
        "ticker": "TEST",
        "identity": {"company_id": "test_co", "ticker": "TEST"},
        "evidence": evidence,
        "financial_package": {
            "company_inputs": {
                "company_id": "test_co",
                "reporting_currency": "USD",
                "history": history if history is not None else [{"period_end": "2026-12-31", "metrics": {"revenue": 26642.0}}],
            }
        },
    }


class AdobeDisclosureExtractionTests(unittest.TestCase):
    def test_inline_adobe_sentences_yield_fy2027_53_week_q1_520m(self):
        calendar = extract_fiscal_calendar(ADOBE_SENTENCES)
        self.assertIsNotNone(calendar)
        self.assertEqual(calendar["fiscal_year"], 2027)
        self.assertEqual(calendar["fiscal_year_label"], "FY2027")
        self.assertEqual(calendar["weeks"], 53)
        self.assertTrue(calendar["is_53_week_year"])
        self.assertEqual(calendar["additional_week_quarter"], "Q1")
        self.assertAlmostEqual(calendar["extra_week_revenue_m"], 520.0)
        self.assertEqual(calendar["currency"], "USD")
        self.assertTrue(calendar["extra_week_revenue_approximate"])
        self.assertIn("53-week", calendar["evidence_quote"])
        self.assertIn("520", calendar["evidence_quote"])

    @unittest.skipUnless(ADOBE_EXHIBIT.exists(), "cached Adobe SEC exhibit body not present")
    def test_cached_adobe_exhibit_yields_fy2027_not_fy2026(self):
        text = ADOBE_EXHIBIT.read_text(encoding="utf-8", errors="replace")
        calendars = extract_fiscal_calendars(text)
        self.assertTrue(calendars)
        fifty_three = [cal for cal in calendars if cal.get("weeks") == 53]
        self.assertEqual(len(fifty_three), 1)
        calendar = fifty_three[0]
        self.assertEqual(calendar["fiscal_year_label"], "FY2027")
        self.assertEqual(calendar["additional_week_quarter"], "Q1")
        self.assertAlmostEqual(calendar["extra_week_revenue_m"], 520.0)
        # The corrected attribution: no 53-week entry for FY2026.
        self.assertFalse(any(cal.get("fiscal_year") == 2026 and cal.get("weeks") == 53 for cal in calendars))


class ReportedVsComparableGrowthTests(unittest.TestCase):
    def test_adobe_numbers_reported_510_comparable_315(self):
        calendar = extract_fiscal_calendar(ADOBE_SENTENCES)
        growth = reported_and_comparable_growth(26642.0, 28000.0, calendar)
        self.assertAlmostEqual(growth["reported_growth"], 0.0510, places=4)
        self.assertAlmostEqual(growth["reported_fiscal_period_growth"], 0.0510, places=4)
        self.assertAlmostEqual(growth["comparable_52_week_growth"], 0.0315, places=4)
        self.assertEqual(growth["weeks"], 53)
        self.assertAlmostEqual(growth["extra_week_revenue_m"], 520.0)
        # Reported inputs are untouched by the normalization.
        self.assertEqual(growth["base_revenue"], 26642.0)
        self.assertEqual(growth["period_revenue"], 28000.0)

    def test_no_calendar_no_fabricated_comparable(self):
        growth = reported_and_comparable_growth(100.0, 110.0, None)
        self.assertAlmostEqual(growth["reported_growth"], 0.10)
        self.assertIsNone(growth["comparable_52_week_growth"])
        self.assertTrue(growth["limitations"])

    def test_53_week_without_amount_has_no_comparable(self):
        calendar = extract_fiscal_calendar("FY2033 is a 53-week fiscal year, with the additional week occurring in Q4.")
        self.assertEqual(calendar["weeks"], 53)
        growth = reported_and_comparable_growth(1000.0, 1100.0, calendar)
        self.assertAlmostEqual(growth["reported_growth"], 0.10)
        self.assertIsNone(growth["comparable_52_week_growth"])

    def test_currency_mismatch_withholds_comparable(self):
        calendar = extract_fiscal_calendar("FY2031 is a 53-week year. The 53rd week in the fourth quarter should add approximately EUR 140 million.")
        growth = reported_and_comparable_growth(10000.0, 11000.0, calendar, currency="USD")
        self.assertIsNone(growth["comparable_52_week_growth"])
        self.assertTrue(any("currency" in item for item in growth["limitations"]))


class GenericWordingVariantTests(unittest.TestCase):
    def test_disclosed_52_week_year(self):
        calendar = extract_fiscal_calendar("Fiscal 2028 will be a 52-week fiscal year.")
        self.assertEqual((calendar["fiscal_year"], calendar["weeks"]), (2028, 52))
        self.assertIsNone(calendar["extra_week_revenue_m"])
        growth = reported_and_comparable_growth(1000.0, 1050.0, calendar)
        self.assertAlmostEqual(growth["comparable_52_week_growth"], growth["reported_growth"])

    def test_unseen_53rd_week_eur_fourth_quarter(self):
        calendar = extract_fiscal_calendar("For fiscal 2031, we expect a 53-week year. The 53rd week, which falls in the fourth quarter, is expected to add approximately €140 million in revenue.")
        self.assertEqual((calendar["fiscal_year_label"], calendar["weeks"], calendar["additional_week_quarter"]), ("FY2031", 53, "Q4"))
        self.assertAlmostEqual(calendar["extra_week_revenue_m"], 140.0)
        self.assertEqual(calendar["currency"], "EUR")

    def test_unseen_additional_fiscal_week_billion_q2(self):
        calendar = extract_fiscal_calendar("We estimate $0.9 billion of revenue from the additional fiscal week occurring in Q2 in fiscal 2030; fiscal 2030 is a 53-week year.")
        self.assertEqual((calendar["fiscal_year"], calendar["weeks"], calendar["additional_week_quarter"]), (2030, 53, "Q2"))
        self.assertAlmostEqual(calendar["extra_week_revenue_m"], 900.0)
        self.assertEqual(calendar["currency"], "USD")

    def test_unseen_gbp_amount_and_quarter(self):
        calendar = extract_fiscal_calendar("FY2029 is a 53-week fiscal year, with the additional week in Q4. We expect the extra week to contribute £75 million to full-year revenue.")
        self.assertEqual((calendar["fiscal_year_label"], calendar["additional_week_quarter"]), ("FY2029", "Q4"))
        self.assertAlmostEqual(calendar["extra_week_revenue_m"], 75.0)
        self.assertEqual(calendar["currency"], "GBP")

    def test_no_disclosure_returns_none_without_fabrication(self):
        self.assertIsNone(extract_fiscal_calendar("Revenue was $5 billion last year and guidance is unchanged."))
        self.assertEqual(extract_fiscal_calendars("The company operates on a 52/53-week fiscal year ending near January 31."), [])
        self.assertIsNone(extract_fiscal_calendar("We expect $520 million of revenue from a new product launch in Q1."))


class StructuredGuidanceIntegrationTests(unittest.TestCase):
    GUIDANCE_TEXT = "We expect full-year FY2027 revenue of $27.6 billion to $28.4 billion."

    def _analysis_with_calendar(self) -> dict:
        return _analysis(
            [
                _evidence("E-GUIDE", self.GUIDANCE_TEXT),
                _evidence("E-CAL", ADOBE_SENTENCES),
            ]
        )

    def test_guidance_attaches_calendar_and_keeps_reported_separate(self):
        guidance = build_structured_guidance(self._analysis_with_calendar(), as_of="2027-03-01", currency="USD")
        calendar = guidance["fiscal_calendar"]
        self.assertIsNotNone(calendar)
        self.assertEqual((calendar["fiscal_year_label"], calendar["weeks"], calendar["additional_week_quarter"]), ("FY2027", 53, "Q1"))
        self.assertAlmostEqual(calendar["extra_week_revenue_m"], 520.0)
        self.assertFalse(any(item.get("fiscal_year") == 2026 and item.get("weeks") == 53 for item in guidance["fiscal_calendars"]))

        revenue = next(item for item in guidance["commitments"] if item["metric"] == "revenue" and item["period"] == "FY2027")
        # Reported guidance is preserved exactly (midpoint 28,000m on the 26,642m base).
        self.assertAlmostEqual(revenue["low"], 27600.0)
        self.assertAlmostEqual(revenue["high"], 28400.0)
        self.assertAlmostEqual(revenue["midpoint"], 28000.0)
        self.assertAlmostEqual(revenue["reported_fiscal_period_growth"], 0.0510, places=4)
        self.assertAlmostEqual(revenue["comparable_52_week_growth"], 0.0315, places=4)

        forward = guidance["by_metric"]["revenue"]
        self.assertEqual(forward["period"], "FY2027")
        self.assertAlmostEqual(forward["midpoint"], 28000.0)
        self.assertAlmostEqual(forward["reported_fiscal_period_growth"], 0.0510, places=4)
        self.assertAlmostEqual(forward["comparable_52_week_growth"], 0.0315, places=4)
        self.assertEqual(forward["fiscal_calendar"]["fiscal_year_label"], "FY2027")

        growth = guidance["fiscal_calendar_growth"]
        self.assertAlmostEqual(growth["guidance_midpoint_reported"], 28000.0)
        self.assertAlmostEqual(growth["reported_growth"], 0.0510, places=4)
        self.assertAlmostEqual(growth["comparable_52_week_growth"], 0.0315, places=4)
        self.assertEqual(growth["base_period"], "FY2026")
        self.assertTrue(any("53-week" in item for item in guidance["limitations"]))

    def test_calendar_does_not_change_credibility(self):
        with_calendar = build_structured_guidance(self._analysis_with_calendar(), as_of="2027-03-01", currency="USD")
        without = build_structured_guidance(_analysis([_evidence("E-GUIDE", self.GUIDANCE_TEXT)]), as_of="2027-03-01", currency="USD")
        self.assertEqual(with_calendar["credibility"], without["credibility"])
        self.assertEqual(with_calendar["historical_accuracy"]["evaluated"], without["historical_accuracy"]["evaluated"])
        self.assertIsNone(without["fiscal_calendar"])
        self.assertIsNone(without["fiscal_calendar_growth"])

    def test_comparison_keeps_reported_classification_and_does_not_mutate_guidance(self):
        guidance = build_structured_guidance(self._analysis_with_calendar(), as_of="2027-03-01", currency="USD")
        before = copy.deepcopy(guidance)
        comparison = compare_guidance_to_forecast(
            guidance,
            {"assumptions": [{"metric": "revenue_level", "values": [28000.0]}]},
            horizon=1,
            forecast_currency="USD",
        )
        self.assertEqual(guidance, before)
        row = next(item for item in comparison["rows"] if item["metric"] == "revenue" and item["period"] == "FY2027")
        # Reported-basis classification is unchanged: the model sits on the reported midpoint.
        self.assertEqual(row["status"], "agree")
        self.assertAlmostEqual(row["guidance_midpoint"], 28000.0)
        self.assertEqual(row["fiscal_calendar"]["weeks"], 53)
        self.assertAlmostEqual(row["reported_fiscal_period_growth"], 0.0510, places=4)
        self.assertAlmostEqual(row["comparable_52_week_growth"], 0.0315, places=4)
        self.assertEqual(comparison["fiscal_calendar"]["fiscal_year_label"], "FY2027")
        self.assertTrue(any("does not alter" in item for item in comparison["limitations"]))

    def test_summary_for_research_carries_calendar_separately(self):
        guidance = build_structured_guidance(self._analysis_with_calendar(), as_of="2027-03-01", currency="USD")
        summary = summary_for_research(guidance)
        self.assertEqual(summary["fiscal_calendar"]["fiscal_year_label"], "FY2027")
        self.assertAlmostEqual(summary["fiscal_calendar_growth"]["comparable_52_week_growth"], 0.0315, places=4)
        forward_revenue = next(row for row in summary["forward_guidance"] if row["metric"] == "revenue")
        self.assertAlmostEqual(forward_revenue["midpoint"], 28000.0)

    def test_prebuilt_commitments_path_attaches_from_analysis_evidence(self):
        commitments = [
            {
                "commitment_id": "revenue:FY2027",
                "metric": "revenue",
                "period": "FY2027",
                "currency": "USD",
                "published": "2026-12-10",
                "original": {"low": 27600.0, "high": 28400.0, "definition": "revenue", "unit": "m", "deadline": None},
                "revisions": [],
                "actual": None,
                "actual_period": "FY2027",
                "abandoned": False,
                "evidence": [{"evidence_id": "E-GUIDE", "source_url": "https://sec.gov/E-GUIDE", "quote": self.GUIDANCE_TEXT, "published_at": "2026-12-10"}],
            }
        ]
        guidance = build_structured_guidance(self._analysis_with_calendar(), as_of="2027-03-01", currency="USD", commitments=commitments)
        self.assertEqual(guidance["fiscal_calendar"]["fiscal_year_label"], "FY2027")
        self.assertAlmostEqual(guidance["commitments"][0]["comparable_52_week_growth"], 0.0315, places=4)


class HistoryPreservationTests(unittest.TestCase):
    def test_trailing_history_calendar_metadata_preserved_separately(self):
        rows = [
            {
                "period_end": "2025-12-31",
                "metrics": {"revenue": 24000.0},
                "weeks": 53,
                "fiscal_calendar": {
                    "fiscal_year": 2025,
                    "fiscal_year_label": "FY2025",
                    "period": "FY2025",
                    "weeks": 53,
                    "extra_week_revenue_m": 300.0,
                    "currency": "USD",
                },
            },
            {"period_end": "2026-12-31", "metrics": {"revenue": 26642.0}},
        ]
        before = copy.deepcopy(rows)
        meta = history_calendar_metadata(rows)
        self.assertEqual(rows, before)  # input rows untouched, nothing injected
        self.assertEqual(len(meta), 1)
        self.assertEqual(meta[0]["period_end"], "2025-12-31")
        self.assertEqual(meta[0]["weeks"], 53)
        self.assertEqual(meta[0]["fiscal_calendar"]["fiscal_year_label"], "FY2025")
        self.assertEqual(meta[0]["metrics_preserved"], {"revenue": 24000.0})
        self.assertNotIn("weeks", rows[1])

    def test_guidance_preserves_history_metadata_without_relabelling(self):
        history = [
            {
                "period_end": "2025-12-31",
                "metrics": {"revenue": 24000.0},
                "fiscal_calendar": {"fiscal_year": 2025, "fiscal_year_label": "FY2025", "period": "FY2025", "weeks": 53, "extra_week_revenue_m": 300.0, "currency": "USD"},
            },
            {"period_end": "2026-12-31", "metrics": {"revenue": 26642.0}},
        ]
        analysis = _analysis(
            [_evidence("E-GUIDE", "We expect full-year FY2027 revenue of $27.6 billion to $28.4 billion."), _evidence("E-CAL", ADOBE_SENTENCES)],
            history=history,
        )
        before = copy.deepcopy(analysis["financial_package"]["company_inputs"]["history"])
        guidance = build_structured_guidance(analysis, as_of="2027-03-01", currency="USD")
        self.assertEqual(analysis["financial_package"]["company_inputs"]["history"], before)
        history_meta = guidance["provenance"]["history_fiscal_calendars"]
        self.assertEqual([(item["fiscal_year_label"], item["weeks"]) for item in history_meta], [("FY2025", 53)])
        # Forward primary stays FY2027; trailing FY2025 metadata is a separate record.
        self.assertEqual(guidance["fiscal_calendar"]["fiscal_year_label"], "FY2027")
        revenue = next(item for item in guidance["commitments"] if item["metric"] == "revenue" and item["period"] == "FY2027")
        self.assertAlmostEqual(revenue["reported_fiscal_period_growth"], 0.0510, places=4)
        self.assertAlmostEqual(revenue["comparable_52_week_growth"], 0.0315, places=4)


if __name__ == "__main__":
    unittest.main()
