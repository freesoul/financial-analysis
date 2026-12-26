"""Milestone 7.5.6 WP8/WP9/WP10/WP11 tests: generic operating-history extraction,
segment matching, consolidated-scope drivers and trend-candidate selection.

All fixtures are synthetic SEC-style HTML tables modelled on the generic defects found
in the frozen 12-issuer cohort (duplicate change columns, percent-of tables, plural
"Quarters Ended" groups with month/day fragment rows, monthly period tokens, duplicate
definition capitalisation). No ticker-specific logic is exercised.
"""

from __future__ import annotations

import unittest
from datetime import UTC, date, datetime

from invest.analysis.independent_forecast import (
    _candidate_historical_revenue_trend,
    _definition_changed_for,
)
from invest.analysis.operating_drivers import (
    _same_segment,
    _segment_for_record,
    _select_pairs,
    extract_operating_drivers,
)
from invest.analysis.operating_history import (
    _aggregate_series,
    _header_columns,
    _metric_for_label,
    extract_observations_from_html,
)


def _extract(html: str, *, published: str = "2026-02-24") -> list[dict]:
    result = extract_observations_from_html(
        html,
        source_url="https://www.sec.gov/Archives/edgar/data/1/000000000126000001/x.htm",
        published_at=f"{published}T00:00:00+00:00",
        available_at=f"{published}T00:00:00+00:00",
        evidence_id="TEST_1",
        company_id="testco",
        currency="USD",
    )
    return result["observations"]


def _sparse_row(cells: dict[int, str], width: int = 48) -> str:
    row = [""] * width
    for index, text in cells.items():
        row[index] = text
    return "<tr>" + "".join(f"<td>{text}</td>" for text in row) + "</tr>"


# MCD-style MD&A bridge: reported-amount year columns followed by $ change and
# currency-translation year columns with the same years (sparse SEC grid spacing).
_BRIDGE_HTML = (
    "<html><body><table>"
    + "".join(
        [
            _sparse_row({12: "Reported amount", 33: "Currency translation benefit/(cost)"}),
            _sparse_row({0: "In millions, except per share data", 6: "2025", 12: "2024", 18: "2023", 27: "2025", 33: "2024", 39: "2023"}),
            _sparse_row({0: "Revenues", 6: "$", 7: "26,885", 12: "$", 13: "25,920", 18: "$", 19: "25,494", 27: "$", 28: "385", 33: "$", 34: "(57)", 39: "$", 40: "22"}),
            _sparse_row({0: "Operating income", 6: "12,393", 12: "11,712", 18: "11,647", 27: "198", 33: "(46)", 39: "19"}),
        ]
    )
    + "</table><table>"
    + "".join(
        [
            _sparse_row({3: "Amount", 15: "Increase/(decrease)", 21: "Increase/(decrease) excluding currency translation"}),
            _sparse_row({0: "Dollars in millions", 3: "2025", 9: "2024", 15: "2025", 21: "2025"}),
            _sparse_row({0: "GAAP operating income", 3: "$", 4: "12,393", 9: "$", 10: "11,712", 15: "6", 17: "%", 21: "4", 23: "%"}),
        ]
    )
    + "</table></body></html>"
)

# DG-style percent-of-net-sales table: every value is a percentage, not a currency level.
_PERCENT_HTML = """
<html><body>
<table>
<tr><td>(Percent of Net Sales)</td><td>2025</td><td>2024</td><td>2023</td></tr>
<tr><td>Net sales</td><td>100.00</td><td>%</td><td>100.00</td><td>%</td><td>100.00</td><td>%</td></tr>
<tr><td>Gross profit</td><td>30.66</td><td>%</td><td>29.59</td><td>%</td><td>30.29</td><td>%</td></tr>
<tr><td>Operating profit</td><td>5.16</td><td>%</td><td>4.22</td><td>%</td><td>6.32</td><td>%</td></tr>
</table>
</body></html>
"""

# MCD/TSM-style 10-Q header: plural "Quarters Ended" group row and a month/day
# fragment row stacked above bare-year columns (sparse SEC grid spacing).
_QUARTER_HTML = (
    "<html><body><table>"
    + "".join(
        [
            _sparse_row({6: "Quarters Ended", 24: "Nine Months Ended"}),
            _sparse_row({6: "September 30,", 24: "September 30,"}),
            _sparse_row({0: "In millions, except per share data", 6: "2026", 15: "2025", 24: "2026", 33: "2025"}),
            _sparse_row({0: "Revenues", 6: "$", 7: "7,157", 15: "$", 16: "7,078", 24: "$", 25: "20,773", 33: "$", 34: "19,876"}),
            _sparse_row({0: "Total revenues", 7: "7,157", 16: "7,078", 25: "20,773", 34: "19,876"}),
        ]
    )
    + "</table></body></html>"
)

# TSM-style monthly revenue report: "August 2026" period tokens with % change columns.
_MONTHLY_HTML = """
<html><body>
<table>
<tr><td>Period</td><td>August 2026</td><td>July 2026</td><td>M-o-M Increase(Decrease)%</td><td>August 2025</td><td>Y-o-Y Increase(Decrease)%</td></tr>
<tr><td>Net Revenue</td><td>514,806</td><td>467,580</td><td>10.1</td><td>335,772</td><td>53.3</td></tr>
</table>
</body></html>
"""


class HeaderColumnTests(unittest.TestCase):
    def test_duplicate_year_change_columns_are_dropped(self):
        def sparse(cells):
            row = [""] * 42
            for index, text in cells.items():
                row[index] = text
            return row

        html_rows = [
            sparse({12: "Reported amount", 33: "Currency translation benefit/(cost)"}),
            sparse({0: "In millions", 6: "2025", 12: "2024", 18: "2023", 27: "2025", 33: "2024", 39: "2023"}),
        ]
        columns, _start = _header_columns(html_rows)
        self.assertEqual([(str(c["date"]), c["kind"]) for c in columns], [("2025-12-31", "annual"), ("2024-12-31", "annual"), ("2023-12-31", "annual")])

    def test_plural_quarters_ended_with_month_day_fragments(self):
        observations = _extract(_QUARTER_HTML, published="2026-11-06")
        quarters = sorted({obs["period_end"] for obs in observations if obs["canonical_metric"] == "revenue" and obs["period_kind"] == "quarter"})
        self.assertEqual(quarters, ["2025-09-30", "2026-09-30"])
        ytd = sorted({obs["period_end"] for obs in observations if obs["period_kind"] == "ytd"})
        self.assertEqual(ytd, ["2025-09-30", "2026-09-30"])
        values = {obs["period_end"]: obs["value"] for obs in observations if obs["definition"] == "Total revenues" and obs["period_kind"] == "quarter"}
        self.assertEqual(values, {"2025-09-30": 7078.0, "2026-09-30": 7157.0})


class ExtractionCorruptionTests(unittest.TestCase):
    def test_bridge_change_columns_do_not_become_levels(self):
        observations = _extract(_BRIDGE_HTML)
        revenues = sorted((obs["period_end"], obs["value"]) for obs in observations if obs["definition"] == "Revenues")
        self.assertEqual(revenues, [("2023-12-31", 25494.0), ("2024-12-31", 25920.0), ("2025-12-31", 26885.0)])
        incomes = sorted((obs["period_end"], obs["value"]) for obs in observations if obs["definition"] == "Operating income")
        self.assertEqual(incomes, [("2023-12-31", 11647.0), ("2024-12-31", 11712.0), ("2025-12-31", 12393.0)])
        gaap = sorted((obs["period_end"], obs["value"]) for obs in observations if obs["definition"] == "GAAP operating income")
        self.assertEqual(gaap, [("2024-12-31", 11712.0), ("2025-12-31", 12393.0)])

    def test_percent_of_table_yields_no_currency_levels(self):
        observations = _extract(_PERCENT_HTML)
        self.assertEqual([obs for obs in observations if obs["unit"] == "m"], [])
        margins = sorted(obs["value"] for obs in observations if obs["canonical_metric"] == "gross_profit")
        self.assertEqual(margins, [])  # gross profit % amounts are not currency levels nor margins here
        fractions = [obs for obs in observations if obs["unit"] == "fraction"]
        self.assertTrue(all(abs(obs["value"]) <= 1.5 for obs in fractions))

    def test_monthly_period_tokens_and_change_columns(self):
        observations = _extract(_MONTHLY_HTML, published="2026-09-10")
        monthly = sorted((obs["period_end"], obs["value"]) for obs in observations if obs["period_kind"] == "month")
        self.assertEqual(monthly, [("2025-08-31", 335772.0), ("2026-07-31", 467580.0), ("2026-08-31", 514806.0)])


class LabelCanonicalisationTests(unittest.TestCase):
    def test_footnote_and_suffix_labels(self):
        cases = {
            "NET REVENUE (Notes 20, 31 and 37)": "revenue",
            "Total revenues from mining operations": "revenue",
            "Revenues from contracts with customers": "revenue",
            "Net revenues and financial income": "revenue",
            "Operating income (loss)": "operating_income",
        }
        for label, expected in cases.items():
            metric, _unit, _clean = _metric_for_label(label, None)
            self.assertEqual(metric, expected, label)

    def test_occupancy_expense_is_not_a_rate(self):
        metric, _unit, _clean = _metric_for_label("Franchised restaurants-occupancy expenses", None)
        self.assertIsNone(metric)
        metric, _unit, _clean = _metric_for_label("Occupancy", None)
        self.assertEqual(metric, "occupancy")

    def test_share_count_rows_are_not_ffo_affo_totals(self):
        metric, unit, _clean = _metric_for_label("Weighted average diluted shares outstanding - AFFO", None)
        self.assertEqual(metric, "diluted_share_count")
        self.assertEqual(unit, "count")
        metric, unit, _clean = _metric_for_label("FFO per common share, basic and diluted", None)
        self.assertEqual(metric, "ffo_per_share")
        self.assertEqual(unit, "currency_per_share")


def _obs(definition: str, period: str, value: float, published: str = "2026-02-01") -> dict:
    return {
        "canonical_metric": "revenue",
        "segment": None,
        "geography": None,
        "period_kind": "annual",
        "period_end": period,
        "period_start": period,
        "value": value,
        "unit": "m",
        "currency": "USD",
        "accounting_basis": "reported",
        "definition": definition,
        "published_at": published,
        "available_at": published,
        "source_url": "https://sec.gov/x",
        "evidence_id": "E",
        "supersession_status": "current",
        "limitations": [],
    }


class AggregationTests(unittest.TestCase):
    def test_duplicate_definition_capitalisation_merges(self):
        observations = [
            _obs("Net Operating Revenues", "2024-12-31", 47061.0),
            _obs("Net operating revenues", "2025-12-31", 47941.0),
        ]
        aggregated = _aggregate_series(observations)
        revenue_series = [s for s in aggregated["series"] if s["canonical_metric"] == "revenue"]
        self.assertEqual(len(revenue_series), 1)
        self.assertEqual(revenue_series[0]["observation_count"], 2)
        self.assertTrue(revenue_series[0]["comparable"])

    def test_same_filing_primary_statement_wins_and_retained_value_recorded(self):
        observations = [
            _obs("Operating income", "2025-12-31", 12393.0),
            _obs("Operating income", "2025-12-31", 4323.0),  # segment-note table later in same filing
        ]
        for obs in observations:
            obs["canonical_metric"] = "operating_income"
        aggregated = _aggregate_series(observations)
        series = aggregated["series"][0]
        self.assertEqual(series["values"], [12393.0])
        self.assertEqual(len(aggregated["conflicts"]), 1)
        conflict = aggregated["conflicts"][0]
        self.assertEqual(conflict["retained_value"], 12393.0)
        self.assertFalse(_definition_changed_for(aggregated, "operating_income", series))


class SegmentMatchingTests(unittest.TestCase):
    def test_normalised_segment_identity(self):
        self.assertTrue(_same_segment("North America Segment", "North America"))
        self.assertTrue(_same_segment("Europe, Middle East & Africa", "EMEA"))
        self.assertTrue(_same_segment("A. Pacific", "Asia Pacific"))
        self.assertTrue(_same_segment("Latin America Segment", "latin   america"))
        self.assertFalse(_same_segment("North America", "Latin America"))
        self.assertFalse(_same_segment("North America", None))

    def test_record_segment_resolution_uses_normalised_labels(self):
        names = ["North America Segment", "Latin America Segment"]
        record = {"segment": "north america"}
        self.assertEqual(_segment_for_record("", record, {}, names), "North America Segment")
        record = {"segment": "EMEA"}
        self.assertEqual(_segment_for_record("", record, {}, ["Europe, Middle East & Africa", "North America"]), "Europe, Middle East & Africa")
        # Text mention without the trailing generic "Segment" suffix.
        self.assertEqual(_segment_for_record("North America grew strongly this year.", {}, {}, names), "North America Segment")


class ConsolidatedDriverTests(unittest.TestCase):
    def _evidence(self, *, segment_value=None, text_segment=""):
        text = f"For the year ended December 31, 2025, ending paid memberships were 100 million and ARM was $120.00 {text_segment}Consolidated revenue was $12.0 billion."
        record = {
            "evidence_id": "EV-1",
            "kind": "earnings_release_excerpt",
            "company_id": "testco",
            "text": text,
            "published_at": "2026-02-01",
            "metadata": {"currency": "USD"},
        }
        if segment_value is not None:
            record["metadata"]["segment"] = segment_value
        return [record]

    def _segment_financials(self):
        return {
            "consolidated_revenue": 12000.0,
            "segments": [
                {"name": "North America Segment", "revenue": 7000.0, "currency": "USD"},
                {"name": "Latin America Segment", "revenue": 5000.0, "currency": "USD"},
            ],
        }

    def test_explicit_consolidated_pair_validates_and_covers_company(self):
        drivers = extract_operating_drivers(
            classification={},
            segment_financials=self._segment_financials(),
            evidence=self._evidence(segment_value="consolidated"),
            as_of=datetime(2026, 12, 26, tzinfo=UTC),
            subject_id="testco",
        )
        members = [d for d in drivers["drivers"] if d["kind"] == "members"]
        self.assertTrue(members)
        self.assertEqual(members[0]["status"], "validated")
        self.assertNotIn("multi-segment issuer; segment reconciliation is not possible", " ".join(members[0].get("limitations") or []))
        validated_pairs = [p for p in drivers["pairs"] if p["status"] == "validated" and p["reconciled"]]
        self.assertEqual(len(validated_pairs), 1)
        self.assertIsNone(validated_pairs[0]["segment"])
        self.assertEqual(drivers["coverage"]["scope"], "consolidated")
        self.assertTrue(drivers["coverage"]["complete"])
        self.assertEqual(drivers["coverage"]["coverage_fraction"], 1.0)

    def test_unknown_scope_in_multi_segment_issuer_still_downgraded(self):
        drivers = extract_operating_drivers(
            classification={},
            segment_financials=self._segment_financials(),
            evidence=self._evidence(),
            as_of=datetime(2026, 12, 26, tzinfo=UTC),
            subject_id="testco",
        )
        members = [d for d in drivers["drivers"] if d["kind"] == "members"]
        self.assertTrue(members)
        self.assertNotEqual(members[0]["status"], "validated")
        self.assertEqual(drivers["coverage"]["coverage_fraction"], 0.0)


class PairSelectionTests(unittest.TestCase):
    def test_segment_key_matching_in_pair_selection(self):
        pair = {
            "pair_id": "pair:members_x_arm:north-america:2025-12-31",
            "status": "validated",
            "reconciled": True,
            "segment": "North America",
            "period_end": "2025-12-31",
        }
        drivers = {
            "pairs": [pair],
            "coverage": {
                "multi_segment": True,
                "complete": True,
                "scope": "segment",
                "segments": [
                    {"segment": "North America Segment", "revenue": 7000.0},
                    {"segment": "Latin America Segment", "revenue": 0.0},
                ],
            },
        }
        selected, refusal = _select_pairs(drivers)
        self.assertIsNone(refusal)
        self.assertEqual(selected, [pair])


def _series(definition, values, *, segment=None, kind="annual"):
    periods = [f"{2023 + i}-12-31" for i in range(len(values))]
    return {
        "canonical_metric": "revenue",
        "period_kind": kind,
        "unit": "m",
        "accounting_basis": "reported",
        "definition": definition,
        "segment": segment,
        "periods": periods,
        "values": values,
        "observations": [{"period_end": p, "value": v, "available_at": f"{int(p[:4]) + 1}-02-20", "published_at": f"{int(p[:4]) + 1}-02-20"} for p, v in zip(periods, values, strict=False)],
        "observation_count": len(values),
        "comparable": len(values) >= 2,
    }


class TrendSelectionTests(unittest.TestCase):
    def test_trend_prefers_consolidated_series_over_segment_series(self):
        consolidated = _series("Total revenues", [1000.0, 1100.0, 1210.0])
        segment = _series("Total revenues", [400.0, 600.0, 900.0], segment="North America")
        history = {"series": [segment, consolidated], "conflicts": []}
        notes: list[str] = []
        candidate = _candidate_historical_revenue_trend(history, 3, date(2026, 12, 26), notes)
        self.assertIsNotNone(candidate)
        self.assertAlmostEqual(candidate["revenue_growth"][0], 0.10, places=6)


if __name__ == "__main__":
    unittest.main()
