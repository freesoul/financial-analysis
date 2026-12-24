"""7.2E tests: market-aware research eligibility + coverage funnel."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument

import unittest

from invest.redflags.research_eligibility import classify_research_eligibility, research_funnel


def _row(**kw):
    base = {"issuer_id": "X", "symbol": "X", "name": "X", "sector": "Technology", "instrument_type": "STK", "asset_class": "equity", "nav": 100.0}
    base.update(kw)
    return base


class EligibilityTests(unittest.TestCase):
    def test_broker_other_real_asset_operating_company_is_eligible(self):
        # eToro-style: asset_class other, real_asset, real sector -> an operating company.
        v = classify_research_eligibility(_row(asset_class="other", instrument_type="real_asset", sector="Technology", name="NVIDIA Corporation"))
        self.assertTrue(v["research_eligible"])
        self.assertEqual(v["kind"], "operating_company")

    def test_reit_is_eligible(self):
        v = classify_research_eligibility(_row(sector="Real Estate", name="VICI Properties Inc"))
        self.assertTrue(v["research_eligible"])

    def test_bank_and_insurer_are_eligible(self):
        self.assertTrue(classify_research_eligibility(_row(sector="Financials", name="BNP Paribas"))["research_eligible"])
        self.assertTrue(classify_research_eligibility(_row(sector="Financials", name="Allianz SE"))["research_eligible"])

    def test_random_unclassified_equity_is_eligible(self):
        # A stock with no sector is still eligible (researched if resolvable), not dropped.
        v = classify_research_eligibility(_row(sector="Unknown", name="Some AG", instrument_type="STK"))
        self.assertTrue(v["research_eligible"])

    def test_etf_fund_cash_crypto_restricted_ineligible(self):
        self.assertFalse(classify_research_eligibility(_row(sector="Funds & ETFs", instrument_type="STK", name="EXUS"))["research_eligible"])
        self.assertFalse(classify_research_eligibility(_row(sector="Cash & Money Market", name="XEON"))["research_eligible"])
        self.assertFalse(classify_research_eligibility(_row(sector="Commodities", asset_class="other", instrument_type="real_asset", name="iShares Physical Gold ETC"))["research_eligible"])
        self.assertFalse(classify_research_eligibility(_row(sector="Digital Assets", asset_class="crypto", name="Bitcoin"))["research_eligible"])
        self.assertFalse(classify_research_eligibility(_row(sector="Energy", name="NOVATEK OAO", restricted=True))["research_eligible"])

    def test_classification_asset_class_overrides(self):
        self.assertFalse(classify_research_eligibility(_row(classification_asset_class="equity_etf", name="SSPX"))["research_eligible"])
        self.assertTrue(classify_research_eligibility(_row(classification_asset_class="reit", name="Realty Income"))["research_eligible"])


class FunnelTests(unittest.TestCase):
    def test_funnel_stages_and_exclusions(self):
        rows = [
            _row(issuer_id="NVDA", name="NVIDIA Corporation", sector="Technology", asset_class="other", instrument_type="real_asset", nav=1000.0),
            _row(issuer_id="XEON", name="XEON", sector="Cash & Money Market", nav=500.0),
            _row(issuer_id="BTC", name="Bitcoin", sector="Digital Assets", asset_class="crypto", nav=200.0),
            _row(issuer_id="UNRES", name="Mystery Co", sector="Unknown", instrument_type="STK", nav=100.0),
        ]
        funnel = research_funnel(rows, resolved_tickers={"NVDA": "NVDA"}, assessed={"NVDA"})
        self.assertEqual(funnel["stages"]["unique_issuers"]["count"], 4)
        self.assertEqual(funnel["stages"]["operating_companies"]["count"], 2)  # NVDA + UNRES
        self.assertEqual(funnel["stages"]["assessed"]["count"], 1)
        excluded_ids = {row["issuer_id"] for row in funnel["excluded"]}
        self.assertEqual(excluded_ids, {"XEON", "BTC"})
        # every exclusion has a reason and NAV
        for row in funnel["excluded"]:
            self.assertTrue(row["reason"])
            self.assertGreaterEqual(row["nav"], 0.0)
        # eligible-but-unresolved is unassessed, not excluded from the denominator
        unresolved_ids = {row["issuer_id"] for row in funnel["eligible_but_unresolved"]}
        self.assertIn("UNRES", unresolved_ids)

    def test_missing_provider_does_not_shrink_denominator(self):
        rows = [_row(issuer_id="A", sector="Technology", name="A Inc", instrument_type="STK", nav=100.0)]
        funnel = research_funnel(rows, resolved_tickers={}, assessed=set())
        self.assertEqual(funnel["stages"]["research_eligible"]["count"], 1)
        self.assertEqual(funnel["stages"]["assessed"]["count"], 0)
        self.assertEqual(len(funnel["eligible_but_unresolved"]), 1)


if __name__ == "__main__":
    unittest.main()
