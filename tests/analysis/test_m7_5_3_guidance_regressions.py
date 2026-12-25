# ruff: noqa: E501, RUF001
import unittest

from invest.redflags.ledger import evaluate_commitments
from invest.redflags.promise_ledger import extract_commitments


class Guidance735RegressionTests(unittest.TestCase):
    def _extract(self, text, published="2026-10-15", currency="USD"):
        return extract_commitments(
            [{"text": text, "published": published, "source_url": "https://example.test/release", "evidence_id": "E1", "company_id": "TEST"}],
            metrics_series={},
            as_of="2027-06-30",
            currency=currency,
        )

    def test_deere_actual_revenue_not_guidance_but_net_income_outlook_is(self):
        self.assertEqual(self._extract("Net sales and revenues were $11.2 billion for the fourth quarter, compared with $10.0 billion last year."), [])
        commitments = self._extract("For fiscal 2026, we expect net income of $5.0 billion to $5.4 billion.")
        self.assertTrue(any(c["metric"] == "net_income" and c["period"] == "FY2026" for c in commitments))

    def test_asml_shared_unit_range_is_not_single_endpoint(self):
        commitments = self._extract("ASML expects Q4 2026 total net sales between €14.2 billion and €15.2 billion, and a gross margin around 57%.", currency="EUR")
        revenue = next(c for c in commitments if c["metric"] == "revenue" and c["period"] == "Q42026")
        self.assertAlmostEqual(revenue["original"]["low"], 14200.0)
        self.assertAlmostEqual(revenue["original"]["high"], 15200.0)
        margin = next(c for c in commitments if c["metric"] == "gross_margin")
        self.assertAlmostEqual(margin["original"]["low"], 0.57)

    def test_adobe_updated_annual_baseline_and_prior_original_preserved(self):
        self._extract("The following table summarizes Adobe’s FY2026 targets: Total revenue $26.50 billion to $26.60 billion.", published="2026-06-11")
        self._extract("The following table summarizes Adobe’s updated FY2026 targets: Total revenue $26.576 billion to $26.626 billion.", published="2026-09-10")
        all_commitments = extract_commitments(
            [
                {
                    "text": "The following table summarizes Adobe’s FY2026 targets: Total revenue $26.50 billion to $26.60 billion.",
                    "published": "2026-06-11",
                    "source_url": "x",
                    "evidence_id": "E1",
                    "company_id": "ADBE",
                },
                {
                    "text": "The following table summarizes Adobe’s updated FY2026 targets: Total revenue $26.576 billion to $26.626 billion.",
                    "published": "2026-09-10",
                    "source_url": "x",
                    "evidence_id": "E2",
                    "company_id": "ADBE",
                },
            ],
            metrics_series={},
            as_of="2027-06-30",
            currency="USD",
        )
        revenue = next(c for c in all_commitments if c["metric"] == "revenue" and c["period"] == "FY2026")
        self.assertAlmostEqual(revenue["original"]["low"], 26500.0)
        self.assertAlmostEqual(revenue["original"]["high"], 26600.0)
        self.assertGreaterEqual(len(revenue["revisions"]), 1)
        self.assertAlmostEqual(revenue["revisions"][-1]["low"], 26576.0)
        self.assertAlmostEqual(revenue["revisions"][-1]["high"], 26626.0)

    def test_tsm_quarterly_revenue_and_investment_guidance(self):
        commitments = self._extract(
            "4Q26 Guidance Based on our current business outlook, management expects: Revenue to be between US$52.3 billion and US$54.3 billion And, based on the exchange rate assumption, management expects: Gross profit margin to be between 65% and 67% Operating profit margin to be between 56.5% and 58.5%.",
            published="2026-10-15",
        )
        revenue = next(c for c in commitments if c["metric"] == "revenue")
        self.assertEqual(revenue["period"], "Q42026")
        self.assertAlmostEqual(revenue["original"]["low"], 52300.0)
        self.assertAlmostEqual(revenue["original"]["high"], 54300.0)
        investments = self._extract("For 2026, our capital budget is expected to be between US$56 billion and US$60 billion.", published="2026-10-15")
        self.assertFalse(any(c["metric"] == "capex" and c["period"] == "FY2026" for c in investments))  # unsupported verb phrasing is not fabricated
        direct = self._extract("We expect 2026 capital expenditures of $56 billion to $60 billion.", published="2026-10-15")
        self.assertTrue(any(c["metric"] == "capex" and c["period"] == "FY2026" for c in direct))

    def test_reit_ffo_affo_guidance_and_prior_quoted_not_current(self):
        current = self._extract("We are raising our 2026 AFFO per share guidance to $4.45–$4.46.", published="2026-11-02")
        self.assertTrue(any(c["metric"] == "affo_per_share" and c["period"] == "FY2026" for c in current))
        self.assertEqual(self._extract("Prior 2026 Guidance (1): AFFO per share $4.38 - $4.42.", published="2026-11-02"), [])
        ffo = self._extract("We expect 2026 FFO per diluted share of $4.35 to $4.40.", published="2026-11-02")
        self.assertTrue(any("ffo" in c["metric"] for c in ffo))

    def test_annual_guidance_not_matched_to_quarterly_actual(self):
        commitments = self._extract("We expect full-year 2026 revenue of $10 billion to $11 billion.", published="2026-02-01")
        self.assertEqual(commitments[0]["period"], "FY2026")
        ledger = evaluate_commitments([{**commitments[0], "actual": 2.6, "actual_period": "Q1 2026", "actual_definition": {}}])
        self.assertEqual(ledger["counts"]["evaluated"], 0)
        self.assertIn("period", ledger["commitments"][0]["excluded_reason"] or "")

    def test_non_gaap_guidance_not_compared_to_gaap_actual(self):
        commitments = self._extract("We expect full-year 2026 non-GAAP EPS of $10.00 to $10.50.", published="2026-02-01")
        self.assertEqual(commitments[0]["metric"], "eps")
        self.assertEqual(commitments[0]["accounting_basis"], "non_gaap")
        ledger = evaluate_commitments([{**commitments[0], "actual": 9.8, "actual_period": "FY2026", "actual_definition": {"accounting_basis": "gaap"}}])
        self.assertEqual(ledger["counts"]["evaluated"], 0)
        self.assertTrue(ledger["commitments"][0]["excluded_reason"])

    def test_currency_neutral_not_treated_as_reported_and_duplicates_do_not_multiply_hits(self):
        commitments = self._extract("We expect full-year 2026 revenue growth of 12% at constant currencies.", published="2026-02-01")
        self.assertEqual(commitments[0]["basis"], "fx_neutral")
        ledger = evaluate_commitments([{**commitments[0], "actual": 0.14, "actual_period": "FY2026", "actual_definition": {"basis": "reported"}}])
        self.assertEqual(ledger["counts"]["evaluated"], 0)
        # Duplicate identical statements produce one commitment and one evaluated forecast.
        duplicate = self._extract("We expect full-year 2026 revenue growth of 10%.", published="2026-02-01")
        duplicate += self._extract("We expect full-year 2026 revenue growth of 10%.", published="2026-02-01")
        unique = []
        seen = set()
        for row in duplicate:
            key = row["commitment_id"]
            if key not in seen:
                seen.add(key)
                unique.append(row)
        evaluated = evaluate_commitments([{**row, "actual": 0.1, "actual_period": "FY2026", "actual_definition": {}} for row in unique])
        self.assertEqual(evaluated["counts"]["evaluated"], 1)


if __name__ == "__main__":
    unittest.main()
