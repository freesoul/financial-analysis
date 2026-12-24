"""7.2E-B diagnostic-model tests against hand-computed exact values and refusal rules."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.diagnostics import accrual_ratios, altman_z_score, beneish_m_score, piotroski_f_score


def _beneish_inputs():
    f = {
        "receivables": 120,
        "revenue": 1000,
        "cogs": 600,
        "current_assets": 400,
        "ppe": 300,
        "depreciation": 40,
        "sga": 150,
        "current_liabilities": 200,
        "total_debt": 100,
        "total_assets": 900,
        "net_income": 60,
        "operating_cash_flow": 30,
    }
    p = {"receivables": 100, "revenue": 900, "cogs": 540, "current_assets": 360, "ppe": 280, "depreciation": 36, "sga": 135, "current_liabilities": 180, "total_debt": 90, "total_assets": 820}
    return f, p


class BeneishTests(unittest.TestCase):
    def test_exact_score(self):
        f, p = _beneish_inputs()
        out = beneish_m_score(f, p)
        self.assertEqual(out["status"], "ok")
        # Hand-computed variables.
        dsri = (120 / 1000) / (100 / 900)
        gmi = ((900 - 540) / 900) / ((1000 - 600) / 1000)
        aqi = (1 - (400 + 300) / 900) / (1 - (360 + 280) / 820)
        sgi = 1000 / 900
        depi = (36 / (36 + 280)) / (40 / (40 + 300))
        sgai = (150 / 1000) / (135 / 900)
        lvgi = ((200 + 100) / 900) / ((180 + 90) / 820)
        tata_ratio = (60 - 30) / 900
        m = -4.84 + 0.920 * dsri + 0.528 * gmi + 0.404 * aqi + 0.892 * sgi + 0.115 * depi - 0.172 * sgai + 4.679 * tata_ratio - 0.327 * lvgi
        self.assertAlmostEqual(out["score"], round(m, 4), places=4)

    def test_refused_for_bank(self):
        f, p = _beneish_inputs()
        self.assertEqual(beneish_m_score(f, p, industry="bank")["status"], "refused")

    def test_refused_when_inputs_missing(self):
        self.assertEqual(beneish_m_score({"revenue": 1}, {})["status"], "refused")


class AltmanTests(unittest.TestCase):
    def test_public_manufacturing_exact(self):
        f = {"working_capital": 100, "total_assets": 1000, "retained_earnings": 200, "ebit": 150, "total_liabilities": 400, "revenue": 1200, "equity": 600}
        out = altman_z_score(f, industry="industrials", variant="public_manufacturing", market_value_equity=600)
        x1, x2, x3, x4, x5 = 100 / 1000, 200 / 1000, 150 / 1000, 600 / 400, 1200 / 1000
        z = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * x4 + 1.0 * x5
        self.assertAlmostEqual(out["score"], round(z, 4), places=4)
        self.assertEqual(out["band"], "safe")

    def test_refused_financial_and_missing(self):
        self.assertEqual(altman_z_score({"total_assets": 1}, industry="bank")["status"], "refused")
        self.assertEqual(altman_z_score({"total_assets": 1})["status"], "refused")


class PiotroskiTests(unittest.TestCase):
    def test_all_signals_positive(self):
        f = {"net_income": 50, "total_assets": 1000, "operating_cash_flow": 80, "long_term_debt": 100, "current_assets": 300, "current_liabilities": 150, "revenue": 1200, "cogs": 700, "equity": 500}
        p = {"net_income": 40, "total_assets": 950, "long_term_debt": 120, "current_assets": 280, "current_liabilities": 160, "revenue": 1100, "cogs": 660, "equity": 500}
        out = piotroski_f_score(f, p)
        self.assertEqual(out["status"], "ok")
        # roa up, cfo>ni, leverage down, cr up, no equity issue, gm: (500/1200=0.4167 vs prior 440/1100=0.4 -> up), turnover up
        self.assertEqual(out["score"], 9)

    def test_refused_without_prior(self):
        self.assertEqual(piotroski_f_score({"net_income": 1}, {})["status"], "refused")


class AccrualTests(unittest.TestCase):
    def test_ratio(self):
        out = accrual_ratios({"net_income": 60, "operating_cash_flow": 30, "total_assets": 900}, {"total_assets": 820})
        self.assertAlmostEqual(out["cash_flow_accrual_ratio"], round(30 / 900, 6))
        self.assertAlmostEqual(out["balance_sheet_accrual_ratio"], round(30 / 820, 6))


if __name__ == "__main__":
    unittest.main()
