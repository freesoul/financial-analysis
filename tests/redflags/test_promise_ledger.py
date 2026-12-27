"""7.2E-E2 tests: automatic management promise ledger from disclosures."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.context_builder import build_payload_from_analysis
from invest.redflags.ledger import evaluate_commitments
from invest.redflags.promise_ledger import build_ledger_inputs, disclosures_from_records, extract_commitments

SERIES = {
    "revenue": [("2022-12-31", 1000.0), ("2023-12-31", 1180.0), ("2024-12-31", 1420.0)],
    "operating_income": [("2022-12-31", 200.0), ("2023-12-31", 236.0), ("2024-12-31", 355.0)],
    "operating_cash_flow": [("2024-12-31", 520.0)],
    "capex": [("2024-12-31", 120.0)],
    "gross_profit": [("2024-12-31", 900.0)],
}
_MARGIN_SERIES = {
    "revenue": [("2025-12-31", 1000.0), ("2026-12-31", 1400.0)],
    "operating_income": [("2025-12-31", 200.0), ("2026-12-31", 300.0)],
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
                {
                    "text": "We expect full-year FY2023 revenue growth of 16% to 20%.",
                    "published_at": "2023-02-01",
                    "url": "https://sec.gov/a",
                    "kind": "filing_excerpt",
                    "company_id": "acme",
                },
            ],
            "financial_package": {
                "company_inputs": {
                    "company_id": "acme",
                    "reporting_currency": "USD",
                    "history": [{"period_end": "2023-12-31", "metrics": {"revenue": 1180.0}}, {"period_end": "2022-12-31", "metrics": {"revenue": 1000.0}}],
                }
            },
        }
        out = build_ledger_inputs(analysis, as_of="2025-01-01", subject_id="acme")
        self.assertEqual(out["commitments"][0]["metric"], "revenue_growth")
        self.assertAlmostEqual(out["commitments"][0]["actual"], 0.18, places=4)
        self.assertIn("https://sec.gov/a", out["sources"])

    def test_no_commitments_records_limitation(self):
        out = build_ledger_inputs({"evidence": [], "financial_package": {"company_inputs": {"company_id": "acme", "history": []}}}, as_of="2025-01-01")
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


class FxAndAccountingBasisTests(unittest.TestCase):
    """7.2G.2 review #4/#5: FX basis on either side, and non-GAAP vs reported basis."""

    def test_constant_currency_before_figure_is_fx_neutral_and_not_reconciled(self):
        series = {"revenue": [("2025-12-31", 1000.0), ("2026-12-31", 1100.0)]}
        for text in (
            "We expect FY2026 constant currency revenue growth of 10%.",
            "We expect FY2026 revenue growth of 10% on a constant currency basis.",
        ):
            commitments = extract_commitments([_disc("2026-02-01", text)], metrics_series=series, as_of="2027-06-01")
            self.assertEqual(len(commitments), 1, text)
            commitment = commitments[0]
            self.assertEqual(commitment["change_type"], "growth_fx_neutral", text)
            self.assertEqual(commitment["basis"], "fx_neutral", text)
            self.assertIsNone(commitment["actual"], text)

    def test_ambiguous_growth_basis_is_retained_but_not_reconciled(self):
        series = {"revenue": [("2025-12-31", 1000.0), ("2026-12-31", 1100.0)]}
        commitment = extract_commitments([_disc("2026-02-01", "We expect FY2026 organic revenue growth of 8%.")], metrics_series=series, as_of="2027-06-01")[0]
        self.assertEqual(commitment["change_type"], "growth_basis_unstated")
        self.assertEqual(commitment["basis"], "unstated")
        self.assertIsNone(commitment["actual"])

    def test_non_gaap_margin_is_not_reconciled_to_reported_actuals(self):
        series = {
            "revenue": [("2026-12-31", 1420.0)],
            "operating_income": [("2026-12-31", 355.0)],
        }
        commitment = extract_commitments([_disc("2026-02-01", "We expect FY2026 non-GAAP operating margin of 30%.")], metrics_series=series, as_of="2027-06-01")[0]
        self.assertEqual(commitment["metric"], "operating_margin")
        self.assertEqual(commitment["accounting_basis"], "non_gaap")
        self.assertIsNone(commitment["actual"])
        self.assertIn("accounting_basis_mismatch", commitment["incomparable_reason"])

    def test_evaluate_commitments_refuses_non_gaap_against_reported_actual(self):
        commitment = {
            "commitment_id": "operating_margin:FY2026",
            "metric": "operating_margin",
            "period": "FY2026",
            "basis": "reported",
            "accounting_basis": "non_gaap",
            "original": {"low": 0.30, "high": 0.30, "definition": "operating_margin", "unit": "pct"},
            "revisions": [],
            "actual": 0.25,
            "actual_period": "FY2026",
            "actual_definition": "operating_margin",
            "actual_accounting_basis": "reported",
        }
        ledger = evaluate_commitments([commitment])
        self.assertEqual(ledger["counts"]["evaluated"], 0)
        self.assertIn("accounting_basis_mismatch", ledger["commitments"][0]["excluded_reason"])


class BelowRevisionOneSidedTests(unittest.TestCase):
    """7.2G.2 review #6: one-sided 'below' revisions must not call abs(None)."""

    def test_at_least_and_at_most_below_prior_range_reverse_the_bound_safely(self):
        disclosures = [_disc("2026-02-01", "FY2026 revenue guidance to be at least 2% below the prior revenue guidance range.")]
        commitment = extract_commitments(disclosures, metrics_series={}, as_of="2027-01-01")[0]
        self.assertEqual(commitment["metric"], "revenue")
        self.assertEqual(commitment["period"], "FY2026")
        self.assertEqual(commitment["change_type"], "prior_guidance_revision")
        self.assertIsNone(commitment["original"]["low"])
        self.assertAlmostEqual(commitment["original"]["high"], -0.02)
        self.assertEqual(commitment["original"]["bound"], "max")
        self.assertEqual(commitment["sign"], "negative")

        disclosures = [_disc("2026-02-01", "FY2026 revenue guidance to be at most 2% below the prior revenue guidance range.")]
        commitment = extract_commitments(disclosures, metrics_series={}, as_of="2027-01-01")[0]
        self.assertAlmostEqual(commitment["original"]["low"], -0.02)
        self.assertIsNone(commitment["original"]["high"])
        self.assertEqual(commitment["original"]["bound"], "min")


class BlockContextSplitTests(unittest.TestCase):
    """7.2G.2 review #7: colon-split fragments keep the opener's guidance/period context."""

    def test_colon_block_figures_keep_the_guidance_opener(self):
        disclosures = [_disc("2026-10-20", "Our FY2026 guidance: revenue of $10 billion and operating margin of 20%.")]
        by_metric = {commitment["metric"]: commitment for commitment in extract_commitments(disclosures, metrics_series={}, as_of="2026-12-20", currency="USD")}
        self.assertIn("revenue", by_metric)
        self.assertIn("operating_margin", by_metric)
        self.assertEqual(by_metric["revenue"]["period"], "FY2026")
        self.assertEqual(by_metric["operating_margin"]["period"], "FY2026")
        self.assertAlmostEqual(by_metric["revenue"]["original"]["low"], 10000.0)
        self.assertAlmostEqual(by_metric["operating_margin"]["original"]["low"], 0.20)


class AccountingBasisIdentityTests(unittest.TestCase):
    """7.2G.2 second review A1: GAAP and non-GAAP promises coexist as separate commitments."""

    def test_gaap_and_non_gaap_margin_coexist_as_separate_commitments(self):
        disclosures = [
            _disc("2026-02-01", "We expect full-year FY2026 GAAP operating margin of 20% to 22%."),
            _disc("2026-02-01", "We expect full-year FY2026 non-GAAP operating margin of 28% to 30%."),
        ]
        commitments = extract_commitments(disclosures, metrics_series=_MARGIN_SERIES, as_of="2027-06-01")
        self.assertEqual(len(commitments), 2)
        by_basis = {commitment["accounting_basis"]: commitment for commitment in commitments}
        self.assertEqual(set(by_basis), {"gaap", "non_gaap"})
        self.assertAlmostEqual(by_basis["gaap"]["original"]["low"], 0.20)
        self.assertAlmostEqual(by_basis["non_gaap"]["original"]["low"], 0.28)
        # The reported-GAAP commitment reconciles to the reported margin; the non-GAAP one does not.
        self.assertAlmostEqual(by_basis["gaap"]["actual"], 300.0 / 1400.0, places=4)
        self.assertIsNone(by_basis["non_gaap"]["actual"])
        self.assertIn("accounting_basis_mismatch", by_basis["non_gaap"]["incomparable_reason"])
        # Distinct identities so ledger/comparison rows cannot be confused by commitment_id.
        self.assertEqual(len({commitment["commitment_id"] for commitment in commitments}), 2)

    def test_unstated_guidance_does_not_absorb_a_non_gaap_commitment(self):
        disclosures = [
            _disc("2026-02-01", "We expect full-year FY2026 operating margin of 20% to 22%."),
            _disc("2026-02-01", "We expect full-year FY2026 non-GAAP operating margin of 28% to 30%."),
        ]
        commitments = extract_commitments(disclosures, metrics_series=_MARGIN_SERIES, as_of="2027-06-01")
        self.assertEqual(len(commitments), 2)
        by_basis = {commitment["accounting_basis"]: commitment for commitment in commitments}
        self.assertEqual(set(by_basis), {None, "non_gaap"})
        self.assertIsNotNone(by_basis[None]["actual"])
        self.assertIsNone(by_basis["non_gaap"]["actual"])

    def test_gaap_and_non_gaap_figures_in_one_sentence_coexist(self):
        # The GAAP figure must not inherit the next figure's "non-GAAP" marker.
        disclosures = [
            _disc("2026-02-01", "We expect full-year FY2026 GAAP operating margin of 20% to 22% and non-GAAP operating margin of 28% to 30%."),
        ]
        commitments = extract_commitments(disclosures, metrics_series=_MARGIN_SERIES, as_of="2027-06-01")
        self.assertEqual(len(commitments), 2)
        by_basis = {commitment["accounting_basis"]: commitment for commitment in commitments}
        self.assertEqual(set(by_basis), {"gaap", "non_gaap"})
        self.assertAlmostEqual(by_basis["gaap"]["original"]["low"], 0.20)
        self.assertAlmostEqual(by_basis["non_gaap"]["original"]["low"], 0.28)
        self.assertIsNotNone(by_basis["gaap"]["actual"])
        self.assertIsNone(by_basis["non_gaap"]["actual"])

    def test_revisions_on_the_same_basis_still_merge(self):
        disclosures = [
            _disc("2026-02-01", "We expect full-year FY2026 GAAP operating margin of 20% to 22%."),
            _disc("2026-05-01", "We are raising guidance: full-year FY2026 GAAP operating margin of 21% to 23%."),
            _disc("2026-08-01", "We are raising guidance again: full-year FY2026 GAAP operating margin of 22% to 24%."),
        ]
        commitments = extract_commitments(disclosures, metrics_series=_MARGIN_SERIES, as_of="2027-06-01")
        self.assertEqual(len(commitments), 1)
        commitment = commitments[0]
        self.assertEqual(commitment["accounting_basis"], "gaap")
        self.assertAlmostEqual(commitment["original"]["low"], 0.20)
        self.assertEqual(len(commitment["revisions"]), 2)
        self.assertAlmostEqual(commitment["revisions"][-1]["low"], 0.22)

    def test_fx_neutral_and_reported_level_targets_do_not_collapse(self):
        disclosures = [
            _disc("2026-02-01", "We expect full-year FY2026 revenue of $1.4 billion to $1.5 billion."),
            _disc("2026-02-01", "We expect full-year FY2026 revenue of $1.3 billion to $1.4 billion on a constant-currency basis."),
        ]
        commitments = extract_commitments(disclosures, metrics_series=_MARGIN_SERIES, as_of="2027-06-01")
        self.assertEqual(len(commitments), 2)
        by_fx_basis = {commitment["basis"]: commitment for commitment in commitments}
        self.assertEqual(set(by_fx_basis), {"reported", "fx_neutral"})
        self.assertAlmostEqual(by_fx_basis["reported"]["original"]["low"], 1400.0)
        self.assertAlmostEqual(by_fx_basis["fx_neutral"]["original"]["low"], 1300.0)
        self.assertIsNotNone(by_fx_basis["reported"]["actual"])
        self.assertIsNone(by_fx_basis["fx_neutral"]["actual"])


class CommaDelimitedFxQualifierTests(unittest.TestCase):
    """7.2G.2 second review A4: a qualifier trailing the figure after a comma still applies."""

    def test_comma_trailing_constant_currency_qualifier_is_fx_neutral(self):
        series = {"revenue": [("2025-12-31", 1000.0), ("2026-12-31", 1100.0)]}
        for text in (
            "We expect full-year FY2026 revenue growth of 10%, on a constant-currency basis.",
            "We expect full-year FY2026 revenue growth of 10%, in constant currency.",
            "We expect full-year FY2026 revenue growth of 10%, on an FX-neutral basis.",
        ):
            commitment = extract_commitments([_disc("2026-02-01", text)], metrics_series=series, as_of="2027-06-01")[0]
            self.assertEqual(commitment["change_type"], "growth_fx_neutral", text)
            self.assertEqual(commitment["basis"], "fx_neutral", text)
            self.assertIsNone(commitment["actual"], text)

    def test_trailing_qualifier_is_not_attached_across_a_new_metric(self):
        series = {"revenue": [("2025-12-31", 1000.0), ("2026-12-31", 1100.0)]}
        text = "We expect full-year FY2026 revenue of $10 billion, while revenue growth of 8% would be on a constant-currency basis."
        commitments = extract_commitments([_disc("2026-02-01", text)], metrics_series=series, as_of="2027-06-01")
        by_type = {commitment["change_type"]: commitment for commitment in commitments}
        # The qualifier belongs to the growth figure, not to the level figure before the comma.
        self.assertEqual(by_type["level"]["basis"], "reported")
        self.assertEqual(by_type["growth_fx_neutral"]["basis"], "fx_neutral")


class IncomparableBiasTests(unittest.TestCase):
    """7.2G.2 second review A3: refused comparisons never surface a midpoint bias."""

    def test_midpoint_bias_is_suppressed_on_accounting_basis_mismatch(self):
        commitment = {
            "commitment_id": "operating_margin:FY2026:non_gaap",
            "metric": "operating_margin",
            "period": "FY2026",
            "basis": "reported",
            "accounting_basis": "non_gaap",
            "original": {"low": 0.28, "high": 0.30, "definition": "operating_margin", "unit": "pct"},
            "actual": 0.21,
            "actual_period": "FY2026",
            "actual_definition": "operating_margin",
            "actual_accounting_basis": "reported",
        }
        row = evaluate_commitments([commitment])["commitments"][0]
        self.assertFalse(row["evaluated"])
        self.assertIn("accounting_basis_mismatch", row["excluded_reason"])
        self.assertIsNone(row["midpoint_bias"])
        self.assertIsNone(row["optimistic"])

    def test_midpoint_bias_is_suppressed_for_fx_neutral_guidance(self):
        commitment = {
            "commitment_id": "revenue:FY2026:fx_neutral",
            "metric": "revenue",
            "period": "FY2026",
            "basis": "fx_neutral",
            "original": {"low": 10000.0, "high": 10500.0, "definition": "revenue", "unit": "m"},
            "actual": 10200.0,
            "actual_period": "FY2026",
            "actual_definition": "revenue",
            "actual_accounting_basis": "reported",
        }
        row = evaluate_commitments([commitment])["commitments"][0]
        self.assertFalse(row["evaluated"])
        self.assertIn("fx_basis_mismatch", row["excluded_reason"])
        self.assertIsNone(row["midpoint_bias"])

    def test_comparable_row_keeps_its_midpoint_bias(self):
        commitment = {
            "commitment_id": "revenue_growth:FY2026",
            "metric": "revenue_growth",
            "period": "FY2026",
            "basis": "yoy",
            "original": {"low": 0.10, "high": 0.15, "definition": "revenue_growth", "unit": "pct"},
            "actual": 0.12,
            "actual_period": "FY2026",
            "actual_definition": "revenue_growth",
            "actual_accounting_basis": "reported",
        }
        row = evaluate_commitments([commitment])["commitments"][0]
        self.assertTrue(row["evaluated"])
        self.assertAlmostEqual(row["midpoint_bias"], -0.005)


def _ownership_evidence(evidence_id, company_id, text, kind="filing_excerpt"):
    record = {
        "evidence_id": evidence_id,
        "kind": kind,
        "text": text,
        "available_at": "2026-02-01",
        "source_url": f"https://sec.gov/{evidence_id}",
    }
    if company_id is not None:
        record["company_id"] = company_id
    return record


def _ownership_analysis(evidence):
    return {
        "ticker": "ACME",
        "identity": {"company_id": "acme", "ticker": "ACME"},
        "evidence": evidence,
        "financial_package": {
            "company_inputs": {
                "company_id": "acme",
                "reporting_currency": "USD",
                "history": [],
            }
        },
    }


class LedgerOwnershipTests(unittest.TestCase):
    """A peer's (or unowned) forward guidance must never become the subject's commitment.

    Exercises ``build_ledger_inputs`` (the shared boundary) and the context-builder
    payload path that derives the subject id from the financial package.
    """

    def test_peer_and_unowned_evidence_never_becomes_subject_commitments(self):
        analysis = _ownership_analysis(
            [
                _ownership_evidence("SUBJ", "acme", "We expect FY2026 revenue growth of 10% to 12%."),
                _ownership_evidence("PEER", "peer_co", "We expect FY2026 revenue growth of 90%.", kind="peer_financial_metric"),
                _ownership_evidence("UNOWNED", None, "We expect FY2026 revenue growth of 75%.", kind="news_headline"),
            ]
        )
        out = build_ledger_inputs(analysis, as_of="2027-01-01")

        self.assertEqual({item["metric"] for item in out["commitments"]}, {"revenue_growth"})
        self.assertAlmostEqual(out["commitments"][0]["original"]["low"], 0.10)
        self.assertAlmostEqual(out["commitments"][0]["original"]["high"], 0.12)
        self.assertIn("excluded", " ".join(out["limitations"]))
        self.assertEqual(out["subject_id"], "acme")

    def test_explicit_peer_disclosures_are_dropped(self):
        disclosures = [
            {
                "text": "We expect FY2026 revenue growth of 50%.",
                "published": "2026-02-01",
                "kind": "peer_financial_metric",
                "company_id": "peer_co",
                "source_url": "https://peer.example/guidance",
            },
            {
                "text": "We expect FY2026 revenue growth of 10% to 12%.",
                "published": "2026-02-01",
                "kind": "filing_excerpt",
                "company_id": "acme",
                "source_url": "https://sec.gov/acme/guidance",
            },
        ]
        out = build_ledger_inputs(_ownership_analysis([]), as_of="2027-01-01", disclosures=disclosures, subject_id="acme")

        self.assertEqual(len(out["commitments"]), 1)
        self.assertAlmostEqual(out["commitments"][0]["original"]["low"], 0.10)
        self.assertIn("excluded", " ".join(out["limitations"]))

    def test_subject_identity_is_required_rather_than_accepting_all_evidence(self):
        analysis = {
            "evidence": [_ownership_evidence("SUBJ", "acme", "We expect FY2026 revenue growth of 10% to 12%.")],
            "financial_package": {"company_inputs": {"history": []}},
        }
        out = build_ledger_inputs(analysis, as_of="2027-01-01")

        self.assertEqual(out["commitments"], [])
        self.assertIn("subject issuer identity", " ".join(out["limitations"]))

    def test_payload_builder_derives_the_subject_id_from_the_financial_package(self):
        analysis = _ownership_analysis(
            [
                _ownership_evidence("SUBJ", "acme", "We expect FY2026 revenue growth of 10% to 12%."),
                _ownership_evidence("PEER", "peer_co", "We expect FY2026 revenue growth of 90%.", kind="peer_financial_metric"),
            ]
        )
        payload = build_payload_from_analysis(analysis, as_of="2027-01-01")
        commitments = payload["guidance"]["commitments"]

        self.assertEqual({item["metric"] for item in commitments}, {"revenue_growth"})
        self.assertAlmostEqual(commitments[0]["original"]["low"], 0.10)
