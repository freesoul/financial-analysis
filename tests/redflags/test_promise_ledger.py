"""7.2E-E2 tests: automatic management promise ledger from disclosures."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.ledger import evaluate_commitments
from invest.redflags.promise_ledger import build_ledger_inputs, extract_commitments

SERIES = {
    "revenue": [("2022-12-31", 1000.0), ("2023-12-31", 1180.0), ("2024-12-31", 1420.0)],
    "operating_income": [("2022-12-31", 200.0), ("2023-12-31", 236.0), ("2024-12-31", 355.0)],
    "operating_cash_flow": [("2024-12-31", 520.0)],
    "capex": [("2024-12-31", 120.0)],
    "gross_profit": [("2024-12-31", 900.0)],
}


def _disc(published, text, url="https://sec.gov/x"):
    return {"published": published, "text": text, "source_url": url, "evidence_id": f"E-{published}-{hash(text) % 10000}", "kind": "filing_excerpt"}


class ExtractionTests(unittest.TestCase):
    def test_extracts_growth_range_and_reconciles_actual(self):
        disclosures = [_disc("2023-02-01", "We expect full-year FY2023 revenue growth of 10% to 15%.")]
        commitments = extract_commitments(disclosures, metrics_series=SERIES, as_of="2025-01-01")
        self.assertEqual(len(commitments), 1)
        c = commitments[0]
        self.assertEqual(c["metric"], "revenue_growth")
        self.assertEqual(c["period"], "FY2023")
        self.assertAlmostEqual(c["original"]["low"], 0.10)
        self.assertAlmostEqual(c["original"]["high"], 0.15)
        # realised growth = 1180/1000 - 1 = 0.18 -> outside range -> miss
        self.assertAlmostEqual(c["actual"], 0.18, places=4)
        ledger = evaluate_commitments(commitments)
        self.assertFalse(ledger["commitments"][0]["hit"])

    def test_point_in_time_cutoff_excludes_future_guidance(self):
        disclosures = [
            _disc("2023-02-01", "We expect full-year FY2023 revenue growth of 10% to 15%."),
            _disc("2024-02-01", "We expect full-year FY2024 revenue growth of 20% to 25%."),
        ]
        early = extract_commitments(disclosures, metrics_series=SERIES, as_of="2023-06-01")
        self.assertEqual([c["period"] for c in early], ["FY2023"])
        late = extract_commitments(disclosures, metrics_series=SERIES, as_of="2024-06-01")
        self.assertEqual([c["period"] for c in late], ["FY2023", "FY2024"])

    def test_actual_after_cutoff_not_used_for_hindsight(self):
        disclosures = [_disc("2023-02-01", "We expect full-year FY2024 revenue growth of 20% to 25%.")]
        # At 2023-06-01 the FY2024 actual does not exist yet -> no actual.
        early = extract_commitments(disclosures, metrics_series=SERIES, as_of="2023-06-01")
        self.assertIsNone(early[0]["actual"])

    def test_operating_margin_level(self):
        disclosures = [_disc("2023-02-01", "We expect full-year FY2024 operating margin of about 25%.")]
        # FY2024 results are not observable on 2025-01-01 (reporting lag): no hindsight.
        early = extract_commitments(disclosures, metrics_series=SERIES, as_of="2025-01-01")
        self.assertIsNone(early[0]["actual"])
        # Once comfortably past the reporting lag the actual reconciles.
        commitments = extract_commitments(disclosures, metrics_series=SERIES, as_of="2025-06-01")
        c = commitments[0]
        self.assertEqual(c["metric"], "operating_margin")
        self.assertAlmostEqual(c["original"]["low"], 0.25)
        self.assertAlmostEqual(c["actual"], 355.0 / 1420.0, places=4)

    def test_revision_counted_once(self):
        disclosures = [
            _disc("2023-02-01", "We expect full-year FY2023 revenue growth of 10% to 15%."),
            _disc("2023-05-01", "We are raising guidance: full-year FY2023 revenue growth of 15% to 20%."),
            _disc("2023-08-01", "We are raising guidance again: full-year FY2023 revenue growth of 18% to 22%."),
        ]
        commitments = extract_commitments(disclosures, metrics_series=SERIES, as_of="2025-01-01")
        self.assertEqual(len(commitments), 1)
        self.assertEqual(len(commitments[0]["revisions"]), 2)
        ledger = evaluate_commitments(commitments)
        # revisions of one commitment count once as one evaluated forecast
        self.assertEqual(ledger["counts"]["evaluated"], 1)

    def test_capex_absolute(self):
        disclosures = [_disc("2023-02-01", "We expect full-year FY2024 capital expenditures of $120 million.")]
        commitments = extract_commitments(disclosures, metrics_series=SERIES, as_of="2025-01-01")
        c = commitments[0]
        self.assertEqual(c["metric"], "capex")
        # 120 million -> 0.12 billion; series capex in millions (120) -> compatible only if units aligned.
        self.assertIsNotNone(c["original"]["low"])

    def test_abandoned_and_shock(self):
        disclosures = [
            _disc("2023-02-01", "We expect full-year FY2023 revenue growth of 10% to 15%."),
            _disc("2023-09-01", "Given the tariff and supply shock, we no longer provide full-year FY2023 revenue growth guidance."),
        ]
        commitments = extract_commitments(disclosures, metrics_series=SERIES, as_of="2025-01-01")
        self.assertTrue(commitments[0]["abandoned"])
        self.assertTrue(commitments[0]["external_shock"])

    def test_non_guidance_sentence_ignored(self):
        disclosures = [_disc("2023-02-01", "Revenue for FY2023 was $4 billion in the prior year.")]
        commitments = extract_commitments(disclosures, metrics_series=SERIES, as_of="2025-01-01")
        self.assertEqual(commitments, [])


class BuildInputsTests(unittest.TestCase):
    def test_build_from_analysis_shape(self):
        analysis = {
            "evidence": [
                {"text": "We expect full-year FY2023 revenue growth of 16% to 20%.", "published_at": "2023-02-01", "url": "https://sec.gov/a"},
            ],
            "financial_package": {
                "company_inputs": {"reporting_currency": "USD", "history": [{"period_end": "2023-12-31", "metrics": {"revenue": 1180.0}}, {"period_end": "2022-12-31", "metrics": {"revenue": 1000.0}}]}
            },
        }
        out = build_ledger_inputs(analysis, as_of="2025-01-01")
        self.assertEqual(out["commitments"][0]["metric"], "revenue_growth")
        self.assertAlmostEqual(out["commitments"][0]["actual"], 0.18, places=4)
        self.assertIn("https://sec.gov/a", out["sources"])

    def test_no_commitments_records_limitation(self):
        out = build_ledger_inputs({"evidence": [], "financial_package": {"company_inputs": {"history": []}}}, as_of="2025-01-01")
        self.assertEqual(out["commitments"], [])
        self.assertTrue(out["limitations"])


if __name__ == "__main__":
    unittest.main()


class QuarterlyTests(unittest.TestCase):
    def test_extract_earnings_guidance_block_and_quarter(self):
        from invest.redflags.promise_ledger import extract_earnings_guidance

        html = (
            "<p>Apple is providing the following guidance for its fiscal 2017 third quarter:</p>"
            "<p>revenue between $43.5 billion and $45.5 billion</p>"
            "<p>gross margin between 37.5 percent and 38.5 percent</p>"
        )
        records = extract_earnings_guidance(html, published="2017-05-02", source_url="https://sec.gov/x")
        self.assertEqual(len(records), 1)
        commitments = extract_commitments(records, metrics_series={}, as_of="2024-01-01")
        by_metric = {c["metric"]: c for c in commitments}
        self.assertIn("revenue", by_metric)
        self.assertEqual(by_metric["revenue"]["period"], "Q32017")
        self.assertAlmostEqual(by_metric["revenue"]["original"]["low"], 43500.0)  # $43.5bn -> millions
        self.assertAlmostEqual(by_metric["gross_margin"]["original"]["low"], 0.375)

    def test_result_statements_are_not_guidance(self):
        from invest.redflags.promise_ledger import extract_commitments

        disclosures = [{"text": "Microsoft today announced the following results for the fiscal year ended June 30, 2025. Earnings per share was $9.00.", "published": "2025-07-30"}]
        self.assertEqual(extract_commitments(disclosures, metrics_series={}, as_of="2026-01-01"), [])

    def test_enrich_series_with_quarters_reconciles(self):
        from invest.redflags.promise_ledger import enrich_metrics_series_with_quarters

        annual = {"revenue": [("2024-12-28", 1000.0)]}
        quarterly = {"revenue": [("2024-12-28", 1000.0), ("2025-03-29", 300.0)], "operating_income": [("2025-03-29", 60.0)]}
        merged = enrich_metrics_series_with_quarters(annual, quarterly)
        revenue = {(p[0], p[1], p[2]) for p in merged["revenue"]}
        self.assertIn(("2025-03-29", 300.0, "quarter"), revenue)
        self.assertIn(("2024-12-28", 1000.0, "annual"), revenue)
        margins = {p[0]: p[1] for p in merged["operating_margin"]}
        self.assertAlmostEqual(margins["2025-03-29"], 0.2)


class ReviewRegressionTests(unittest.TestCase):
    def test_fy_never_reads_a_quarterly_point(self):
        # FY2024 must not be satisfied by a Q1-2024 revenue point; only an annual point counts.
        series = {"revenue": [("2024-03-31", 300.0, "quarter"), ("2024-12-31", 1400.0, "annual")]}
        from invest.redflags.promise_ledger import extract_commitments

        disclosures = [_disc("2023-06-01", "We expect full-year FY2024 revenue of $1.4 billion to $1.5 billion.")]
        c = extract_commitments(disclosures, metrics_series=series, as_of="2025-06-01")[0]
        self.assertAlmostEqual(c["actual"], 1400.0)  # annual, not the 300 Q1 point

    def test_quarter_never_reads_an_annual_point(self):
        series = {"revenue": [("2024-12-31", 1400.0, "annual"), ("2024-03-31", 300.0, "quarter")]}
        from invest.redflags.promise_ledger import extract_commitments

        disclosures = [_disc("2023-06-01", "We provide guidance for its fiscal 2024 first quarter: revenue between $280 million and $320 million.")]
        c = extract_commitments(disclosures, metrics_series=series, as_of="2025-06-01")[0]
        self.assertAlmostEqual(c["actual"], 300.0)  # quarter, not the annual point

    def test_mixed_unit_range_is_scaled_per_endpoint(self):
        from invest.redflags.promise_ledger import _parse_range

        low, high, unit = _parse_range("revenue between $900 million and $1 billion", "revenue")
        self.assertAlmostEqual(low, 0.9)
        self.assertAlmostEqual(high, 1.0)
        self.assertEqual(unit, "bn")

    def test_actual_not_used_on_period_end_date(self):
        # FY2024 end 2024-12-31 is not observable on 2025-01-01 (reporting lag).
        series = {"revenue": [("2024-12-31", 1400.0, "annual")]}
        from invest.redflags.promise_ledger import extract_commitments

        disclosures = [_disc("2023-06-01", "We expect full-year FY2024 revenue of $1.3 billion to $1.5 billion.")]
        self.assertIsNone(extract_commitments(disclosures, metrics_series=series, as_of="2025-01-01")[0]["actual"])
        self.assertIsNotNone(extract_commitments(disclosures, metrics_series=series, as_of="2025-06-01")[0]["actual"])
