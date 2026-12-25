"""7.2E-E2 tests: automatic management promise ledger from disclosures."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.ledger import evaluate_commitments
from invest.redflags.promise_ledger import build_ledger_inputs, disclosures_from_records, extract_commitments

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


class RealGuidancePhraseTests(unittest.TestCase):
    """7.2G.1/#4: common earnings-release guidance phrasings parse into the ledger metric set."""

    def _extract(self, text, *, published="2026-10-20", as_of="2026-12-20", metrics_series=None):
        disclosures = [_disc(published, text)]
        return extract_commitments(disclosures, metrics_series=metrics_series or {}, as_of=as_of, currency="USD")

    def test_operating_income_growth_plus_is_a_one_sided_minimum(self):
        commitments = self._extract("Our forecast implies annual operating income growth of 20%+ for 2026.")
        self.assertEqual(len(commitments), 1)
        commitment = commitments[0]
        self.assertEqual(commitment["metric"], "operating_income_growth")
        self.assertEqual(commitment["period"], "FY2026")
        self.assertEqual(commitment["basis"], "yoy")
        self.assertAlmostEqual(commitment["original"]["low"], 0.20)
        self.assertIsNone(commitment["original"]["high"])  # no fabricated upper bound
        self.assertEqual(commitment["original"]["bound"], "min")
        self.assertTrue(commitment["original"]["directional"])
        self.assertEqual(commitment["bound"], "min")
        self.assertTrue(commitment["directional"])

    def test_at_least_and_approximate_bounds(self):
        at_least = self._extract("We expect FY2027 operating margin of at least 30%.")[0]
        self.assertEqual(at_least["metric"], "operating_margin")
        self.assertAlmostEqual(at_least["original"]["low"], 0.30)
        self.assertIsNone(at_least["original"]["high"])
        self.assertEqual(at_least["original"]["bound"], "min")

        approximate = self._extract("We expect FY2027 operating margin of ~30%.")[0]
        self.assertAlmostEqual(approximate["original"]["low"], 0.30)
        self.assertAlmostEqual(approximate["original"]["high"], 0.30)
        self.assertTrue(approximate["original"]["directional"])

    def test_reproduction_phrase_yields_growth_and_bps_margin(self):
        text = "Our updated 2026 margin guidance includes ~30 bps negative... Our forecast implies annual operating income growth of 20%+ for 2026."
        by_metric = {commitment["metric"]: commitment for commitment in self._extract(text)}

        growth = by_metric["operating_income_growth"]
        self.assertEqual(growth["period"], "FY2026")
        self.assertAlmostEqual(growth["original"]["low"], 0.20)
        self.assertIsNone(growth["original"]["high"])
        self.assertEqual(growth["original"]["bound"], "min")

        margin = by_metric["operating_margin"]
        self.assertEqual(margin["period"], "FY2026")
        self.assertAlmostEqual(margin["original"]["low"], -0.003)
        self.assertEqual(margin["change_type"], "bps_impact")
        self.assertTrue(margin["directional"])

    def test_nflx_decomposition_and_reversed_order(self):
        for text in (
            "We expect revenue of $51.1B, or growth of 13% (+12% on a F/X neutral basis). This is 0.2% below the mid-point of our prior 2026 revenue forecast range.",
            "Our 2026 revenue guidance is .2% below the mid-point of our prior 2026 revenue forecast range, growth of 13% and +12% on a F/X neutral basis, with revenue of $51.1B.",
        ):
            observations = self._extract(text)
            by_type = {c["change_type"]: c for c in observations}
            for kind, value in (("level", 51100), ("growth_reported", 0.13), ("growth_fx_neutral", 0.12), ("prior_guidance_revision", -0.002)):
                self.assertAlmostEqual(by_type[kind]["original"]["low"], value)
                self.assertEqual(by_type[kind]["period"], "FY2026")
            self.assertEqual(by_type["prior_guidance_revision"]["comparison_reference"], "prior FY2026 revenue range midpoint")

    def test_bps_sign_and_period(self):
        for phrase, expected in (("30 basis points negative impact", -0.003), ("30 bps headwind", -0.003), ("50 bps tailwind", 0.005), ("expanded 50 bps", 0.005)):
            item = self._extract(f"Our FY2026 operating margin guidance {phrase}.")[0]
            self.assertEqual(item["change_type"], "bps_impact")
            self.assertEqual(item["reference_metric"], "operating_margin")
            self.assertAlmostEqual(item["original"]["low"], expected)
        item = self._extract("We expect Q4 2026 operating margin of ~30%.")[0]
        self.assertEqual(item["period"], "Q42026")
        self.assertEqual(item["change_type"], "level")

    def test_operating_cash_flow_target_for_fiscal_2027_is_scaled_to_millions(self):
        commitment = self._extract("We expect operating cash flow of ~$11 billion for fiscal 2027.")[0]
        self.assertEqual(commitment["metric"], "operating_cash_flow")
        self.assertEqual(commitment["period"], "FY2027")
        self.assertEqual(commitment["original"]["unit"], "m")
        self.assertAlmostEqual(commitment["original"]["low"], 11000.0)
        self.assertAlmostEqual(commitment["original"]["high"], 11000.0)
        self.assertTrue(commitment["directional"])  # "~" is approximate, not a fabricated range

    def test_absolute_range_phrasings_map_to_the_right_metric_and_scale(self):
        disclosures = [
            _disc("2026-10-20", "We expect operating income of $4.0 billion to $4.2 billion for FY2027."),
            _disc("2026-10-20", "We expect full-year FY2027 free cash flow of $1.2-$1.4 billion."),
            _disc("2026-10-20", "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion."),
            _disc("2026-10-20", "We expect full-year FY2027 capex of $900 million-$1 billion."),
            _disc("2026-10-20", "We expect FY2027 EPS of $2.50 to $2.75."),
            _disc("2026-10-20", "We expect FY2027 revenue growth of 8%-10%."),
        ]
        by_metric = {commitment["metric"]: commitment for commitment in extract_commitments(disclosures, metrics_series={}, as_of="2026-12-20", currency="USD")}

        operating_income = by_metric["operating_income"]
        self.assertAlmostEqual(operating_income["original"]["low"], 4000.0)
        self.assertAlmostEqual(operating_income["original"]["high"], 4200.0)

        fcf = by_metric["fcf"]
        self.assertAlmostEqual(fcf["original"]["low"], 1200.0)
        self.assertAlmostEqual(fcf["original"]["high"], 1400.0)

        revenue = by_metric["revenue"]
        self.assertAlmostEqual(revenue["original"]["low"], 10000.0)
        self.assertAlmostEqual(revenue["original"]["high"], 10500.0)

        capex = by_metric["capex"]
        self.assertAlmostEqual(capex["original"]["low"], 900.0)
        self.assertAlmostEqual(capex["original"]["high"], 1000.0)

        eps = by_metric["eps"]
        self.assertEqual(eps["original"]["unit"], "usd")
        self.assertAlmostEqual(eps["original"]["low"], 2.50)
        self.assertAlmostEqual(eps["original"]["high"], 2.75)

        growth = by_metric["revenue_growth"]
        self.assertAlmostEqual(growth["original"]["low"], 0.08)
        self.assertAlmostEqual(growth["original"]["high"], 0.10)

    def test_bare_number_without_a_metric_cue_is_not_guidance(self):
        self.assertEqual(self._extract("We served 300 million members."), [])
        self.assertEqual(self._extract("We expect to reach 300 million members in 2026."), [])

    def test_disclosures_from_records_carries_available_at_and_metadata_published(self):
        adapted = disclosures_from_records(
            [
                {"text": "We expect full-year FY2027 revenue growth of 5% to 7%.", "available_at": "2026-10-20T20:00:00Z", "evidence_id": "E1"},
                {"text": "We expect full-year FY2027 operating margin of 28% to 30%.", "available_at": "2027-02-01T20:00:00Z", "evidence_id": "E2"},
                {"text": "We expect full-year FY2027 capex of $2 billion.", "metadata": {"published": "2026-10-20"}, "evidence_id": "E3"},
            ]
        )
        self.assertEqual([item["published"] for item in adapted], ["2026-10-20", "2027-02-01", "2026-10-20"])

        early = extract_commitments(adapted, metrics_series={}, as_of="2026-12-20", currency="USD")
        self.assertEqual({commitment["metric"] for commitment in early}, {"revenue_growth", "capex"})
        late = extract_commitments(adapted, metrics_series={}, as_of="2027-03-01", currency="USD")
        self.assertEqual({commitment["metric"] for commitment in late}, {"revenue_growth", "operating_margin", "capex"})
