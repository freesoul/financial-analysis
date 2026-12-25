"""Offline tests for deterministic economic classification (7.1.3B)."""

import unittest

from invest.portfolio.classification import classification_coverage, classify_instrument, infer_from_name, sector_from_sic
from invest.portfolio.classification_apply import apply_classification_to_positions, classify_portfolio


class ClassificationTests(unittest.TestCase):
    def test_sic_mapping_handles_reits_and_generic_groups(self):
        self.assertEqual(sector_from_sic("6798", "Real Estate Investment Trusts")[0], "Real Estate")
        self.assertEqual(sector_from_sic("2834", "Pharmaceutical Preparations")[0], "Health Care")
        self.assertEqual(sector_from_sic("6021", "National Commercial Banks")[0], "Financials")
        self.assertEqual(sector_from_sic("3674", "Semiconductors")[0], "Technology")
        self.assertEqual(sector_from_sic("9999", "Unknown")[0], "Unknown")

    def test_name_structure_inference(self):
        self.assertEqual(infer_from_name("iShares Physical Gold ETC")["asset_class"], "listed_precious_metal")
        self.assertEqual(infer_from_name("Xtrackers II EUR Overnight Rate Swap UCITS ETF 1C")["asset_class"], "overnight_rate_etf")
        self.assertEqual(infer_from_name("iShares $ Treasury Bond 7-10yr UCITS ETF")["asset_class"], "government_bond")
        self.assertEqual(infer_from_name("SPDR S&P 500 UCITS ETF (Acc)")["asset_class"], "equity_etf")
        self.assertEqual(infer_from_name("BNP Paribas"), {})

    def test_curated_ticker_resolves_currency_segment(self):
        classification = classify_instrument({"instrument_id": "x", "symbol": "AVGO.EUR", "name": "Broadcom Inc"}, {"exchange": "FRA", "currency": "EUR"})
        self.assertEqual(classification.sector, "Technology")
        self.assertEqual(classification.source, "curated_instrument_table")
        self.assertEqual(classification.confidence, "high")

    def test_unknown_stays_unknown(self):
        classification = classify_instrument({"instrument_id": "y", "symbol": "ZZZZ", "name": "ZZZZ"}, {"exchange": "GETTEX2", "currency": "EUR"})
        self.assertEqual(classification.sector, "Unknown")
        self.assertEqual(classification.source, "unclassified")

    def test_classification_application_does_not_overwrite_unknown_with_guess(self):
        portfolio = {"instruments": {"i": {"instrument_id": "i", "symbol": "ZZZZ", "name": "ZZZZ", "asset_class": "equity"}}, "lots": [], "listings": {}}
        summary = classify_portfolio(portfolio)
        self.assertEqual(summary["classified_count"], 0)
        positions = [{"instrument_id": "i", "sector": "Unknown", "country": "Unknown", "market_value_base": 100.0}]
        enriched = apply_classification_to_positions(portfolio, positions)
        self.assertEqual(enriched[0]["sector"], "Unknown")

    def test_provider_name_classifies_listed_fund_heuristic(self):
        classification = classify_instrument({"instrument_id": "z", "symbol": "VWCE", "name": "VWCE"}, {"exchange": "IBIS", "currency": "EUR"}, {"provider_name": "Vanguard FTSE All-World UCITS ETF"})
        # The provider name is a fund hint; sector/asset class are filled without a sector fetch.
        self.assertEqual(classification.asset_class, "equity_etf")
        self.assertEqual(classification.source, "instrument_name_structure")

    def test_classified_equity_fills_sector(self):
        portfolio = {
            "instruments": {"a": {"instrument_id": "a", "symbol": "RHM.DE", "name": "Rheinmetall AG", "asset_class": "equity"}},
            "listings": {"l": {"exchange": "FRA", "currency": "EUR"}},
            "lots": [{"instrument_id": "a", "listing_id": "l", "market_value": 100.0, "market_value_currency": "EUR"}],
        }
        summary = classify_portfolio(portfolio)
        self.assertEqual(portfolio["instruments"]["a"]["classification"]["sector"], "Industrials")
        self.assertEqual(portfolio["instruments"]["a"]["classification"]["country"], "Germany")
        self.assertEqual(summary["classified_count"], 1)

    def test_nav_weight_coverage(self):
        rows = [{"instrument_id": "a", "sector": "Technology"}, {"instrument_id": "b", "sector": "Unknown"}]
        positions = [{"instrument_id": "a", "market_value_base": 75.0}, {"instrument_id": "b", "market_value_base": 25.0}]
        coverage = classification_coverage(rows, positions)
        self.assertAlmostEqual(coverage["classified_nav_weight_pct"], 75.0)
        self.assertAlmostEqual(coverage["unknown_sector_weight_pct"], 25.0)


if __name__ == "__main__":
    unittest.main()


class AIClassificationTests(unittest.TestCase):
    class _FakeAI:
        def __init__(self, answer, budget_eur=3.0, spent=0.0):
            self.answer = answer
            self.budget_eur = budget_eur
            self.spent_eur = spent
            self.calls = 0

        def chat_json(self, role, system, user, *, max_output_tokens=200, **kwargs):
            self.calls += 1
            if self.spent_eur >= self.budget_eur:
                from invest.errors import ValidationError

                raise ValidationError("budget")
            return self.answer

    def test_ai_answer_is_accepted_only_with_enough_confidence(self):
        from invest.portfolio.classification import ai_classify

        high = self._FakeAI({"sector": "Industrials", "industry": "Aerospace", "country": "France", "asset_class": "equity", "confidence": "high"})
        state = {}
        result = ai_classify(high, {"name": "Thales", "symbol": "HO"}, {"exchange": "SBF", "currency": "EUR"}, budget_state=state)
        self.assertEqual(result["sector"], "Industrials")
        self.assertEqual(result["confidence"], "high")
        self.assertTrue(result["unverified"])

    def test_ai_low_confidence_is_rejected(self):
        from invest.portfolio.classification import ai_classify

        low = self._FakeAI({"sector": "Technology", "confidence": "low"})
        result = ai_classify(low, {"name": "X", "symbol": "X"}, {}, budget_state={})
        self.assertIsNone(result)

    def test_ai_budget_exhaustion_stops_calls(self):
        from invest.portfolio.classification import ai_classify

        class _BudgetAI(self._FakeAI):
            def chat_json(self, role, system, user, *, max_output_tokens=200, **kwargs):
                from invest.company.ai import BudgetExceededError

                raise BudgetExceededError("cap")

        result = ai_classify(_BudgetAI({}), {"name": "X", "symbol": "X"}, {}, budget_state={})
        self.assertIsNone(result)


class ClassifyPortfolioAITests(unittest.TestCase):
    class _FakeAI:
        def __init__(self):
            self.spent_eur = 0.0
            self.budget_eur = 3.0
            self.calls = 0

        def chat_json(self, role, system, user, *, max_output_tokens=200, **kwargs):
            self.calls += 1
            return {"sector": "Industrials", "industry": "Aerospace", "country": "France", "asset_class": "equity", "confidence": "high"}

    def test_ai_used_only_for_unknown_and_without_client_stays_offline(self):
        from invest.portfolio.classification_apply import classify_portfolio

        portfolio = {
            "instruments": {"z": {"instrument_id": "z", "symbol": "ZZZZ", "name": "ZZZZ"}},
            "listings": {"l": {"exchange": "GETTEX2", "currency": "EUR"}},
            "lots": [{"instrument_id": "z", "listing_id": "l", "market_value": 1.0}],
        }
        # No AI client -> stays Unknown and no network/closure.
        summary = classify_portfolio(portfolio)
        self.assertEqual(portfolio["instruments"]["z"]["classification"]["sector"], "Unknown")
        self.assertIsNone(summary.get("ai_budget_state"))

        # With an AI client the unknown instrument is classified and flagged unverified.
        ai = self._FakeAI()
        summary = classify_portfolio(portfolio, ai_client=ai)
        self.assertEqual(ai.calls, 1)
        self.assertEqual(portfolio["instruments"]["z"]["classification"]["sector"], "Industrials")
        self.assertTrue(portfolio["instruments"]["z"]["classification"].get("unverified"))
