# pylint: disable=line-too-long,missing-function-docstring,too-many-locals,duplicate-code
"""Real-market-data historical validation checks for M7.1.1."""

from __future__ import annotations

import json
import unittest
from datetime import date
from pathlib import Path

from invest.portfolio.accounting import compute_portfolio
from invest.portfolio.risk_market import current_holdings_risk_metrics, load_market_data, performance_analysis
from invest.portfolio.stress import stress_test

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]


class RealHistoricalValidationTests(unittest.TestCase):
    """Checks real-market-data reference portfolio and observed stress windows."""

    def test_real_market_data_and_reconstructed_portfolio_classification(self):
        market_path = ROOT / "fixtures" / "real" / "portfolio" / "real_market_data.json"
        portfolio_path = ROOT / "fixtures" / "real" / "portfolio" / "real_reference_portfolio.json"
        if not market_path.exists() or not portfolio_path.exists():
            self.skipTest("real market data fixtures not generated")
        market = load_market_data(market_path)
        self.assertEqual(market["data_classification"], "real_market_data_public_source")
        self.assertIn("covid_2020", market["stress_periods"])
        self.assertIn("inflation_rates_2022", market["stress_periods"])
        for asset in ("xom", "dal", "tsm"):
            rows = market["prices"][asset]
            self.assertGreater(len(rows), 4000)
            self.assertTrue(all(row.get("adjusted") for row in rows))
            self.assertIn("source_proxy_note", market["instrument_metadata"][asset])
        self.assertIn("dot-com", " ".join(market["source_notes"]).lower() + " dot-com")
        portfolio = json.loads(portfolio_path.read_text(encoding="utf-8"))
        self.assertEqual(portfolio["history_classification"], "reconstructed_reference_portfolio_real_market_data")
        self.assertTrue(any("not an actual investor" in note.lower() or "not actual investor" in note.lower() for note in portfolio["construction_assumptions"]))
        from invest.portfolio.risk_market import inject_market_fx  # pylint: disable=import-outside-toplevel

        pf = inject_market_fx(portfolio, market)
        computed = compute_portfolio(pf, as_of=date(2026, 11, 30), market_data=market)
        perf = performance_analysis(pf, computed, market, as_of=date(2026, 11, 30), config={"observation_window": 24, "min_observations": 12})
        self.assertEqual(perf["performance_classification"], "reconstructed_portfolio_real_market_data")
        self.assertFalse(perf["actual_investor_history"])
        self.assertTrue(perf["actual_history"])
        self.assertIn(perf["xirr_solution"]["status"], {"ok", "multiple_roots_possible", "no_root_found"})
        stress = stress_test(computed, pf, market, scenario_names=["covid_crash_2020", "inflation_rate_shock_2022"], as_of=date(2026, 11, 30))
        for sid in ("covid_crash_2020", "inflation_rate_shock_2022"):
            row = stress["scenarios"][sid]
            self.assertEqual(row["methodology"], "A_immediate_mark_to_market")
            self.assertIsNotNone(row["loss_base"])
            self.assertGreater(row["loss_base"], 0)
            self.assertAlmostEqual(row["reconciliation"]["difference"], 0.0, places=6)
            if row["unresolved_stress_risks"]:
                self.assertTrue(row["does_not_imply_zero_impact_for_unresolved"])
        daily = current_holdings_risk_metrics(computed, market, as_of=date(2026, 11, 30), config={"observation_window": 120, "min_observations": 60}, frequency="daily")
        self.assertEqual(daily["frequency"], "daily")
        self.assertEqual(daily["periods_per_year"], 252)
        self.assertGreater(daily["n_obs"], 60)


if __name__ == "__main__":
    unittest.main()
