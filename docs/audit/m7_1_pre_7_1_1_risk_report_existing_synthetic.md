# Portfolio Risk Report — synthetic-existing-risk-demo
- As of: **2026-12-22**; base currency **EUR**; current portfolio value **241,086.91 EUR**.
- Read-only risk analysis only. No optimization, allocation recommendation, or trade execution is produced.

## 1. Current allocation and hidden concentration
- bond: 92,212.82 (38.25%)
- crypto: 64,681.92 (26.83%)
- equity: 59,337.10 (24.61%)
- cash: 13,071.98 (5.42%)
- money_market: 8,734.73 (3.62%)
- listed_precious_metal: 1,882.11 (0.78%)
- fund: 1,110.93 (0.46%)
- physical_precious_metal: 55.34 (0.02%)
- Economic factor concentration HHI: 0.3331; effective factors: 3.00; issuer HHI: 0.2763.
- Unmapped economic exposure: 0.00 (0.00%); unmapped is explicit and not assumed zero risk.
- Diversification quality: diversification ratio 1.227; effective number of bets 1.06; correlation coverage 334 observations; excluded weight 0.0000.
- Largest risk contributors (component risk contributions reconcile to portfolio volatility):
  - manual_eth_eur: 96.96% of portfolio volatility
  - nyse_ustest_usd: 2.64% of portfolio volatility
  - xetra_vwce_eur: 0.12% of portfolio volatility
  - nyse_arca_gld_usd: 0.10% of portfolio volatility
  - lse_ul_gbp: 0.09% of portfolio volatility
  - nasdaq_aapl_usd: 0.05% of portfolio volatility
  - otc_priv_chf: -0.05% of portfolio volatility
  - xetra_sap_eur: 0.04% of portfolio volatility
  - Reconciliation sum: 1.000000 (target 1.0).
- Stress-period correlation increases (diversification benefits weakening):
  - dotcom_2000_2002: nyse_ustest_usd|xetra_mmf1_eur 0.05→0.33; lse_ul_gbp|manual_xau_physical_eur 0.09→0.36
  - gfc_2007_2009: manual_eth_eur|otc_priv_chf -0.13→0.50; crypto_btc_usd|nyse_arca_gld_usd 0.06→0.43
  - euro_sovereign_2010_2012: crypto_btc_usd|manual_eth_eur 0.03→0.31; lse_ul_gbp|otc_priv_chf 0.13→0.39
  - inflation_rates_2022: crypto_btc_usd|nyse_arca_gld_usd 0.06→0.72; manual_eth_eur|manual_xau_physical_eur 0.07→0.72

## 2. Historical portfolio performance
- Basis: **hypothetical_historical_performance_of_current_holdings**; actual_history=False; hypothetical_current_holdings=True.
- Limitation: Hypothetical historical performance of today's holdings, not actual historical portfolio performance; imported statement snapshot history is insufficient for actual path reconstruction.
- Period 2021-12-28 to 2026-11-28; TWR 1.17%; MWR/XIRR 0.24%; benchmark 16.48%; excess -15.31%.
- Gains/flows: realized 0.00; unrealized 200,367.92; dividends/distributions 54.90; fees 9.98; financing 0.00; contributions 6,916.02; withdrawals -1,000.00.
- Local-currency total return 21.77%; base-currency total return 1.17%; FX contribution -16.92%.

## 3. Risk metrics
- Status ok; sample 59 observations (minimum 24); volatility standard error approx 0.011783312494608282.
- Annualized volatility: 12.80%
- Downside volatility: 0.083
- Maximum drawdown: -28.75% (recovery periods: 59; recovery: True)
- Historical VaR: 6.65% at 95% confidence
- CVaR/Expected Shortfall: 7.19% at 95% confidence
- Beta vs benchmark: 0.110
- Sharpe ratio: -0.144
- Sortino ratio: -0.221
- Calmar ratio: 0.008
- Tracking error: 0.163
- Information ratio: -0.166

## 4. Economic factor look-through
- Interest rates: allocated 107,483.53 (44.58%); verified 0.00, assumption 0.00, qualitative 107,483.53; categories {'direct_balance_sheet': 107483.53262700001}; unresolved_risk=True.
- dynamic:crypto: allocated 64,681.92 (26.83%); verified 0.00, assumption 0.00, qualitative 64,681.92; categories {'direct_balance_sheet': 64681.920208193296}; unresolved_risk=True.
- Consumer demand: allocated 59,612.18 (24.73%); verified 0.00, assumption 0.00, qualitative 59,612.18; categories {'indirect_fund': 1110.925326696, 'direct_balance_sheet': 58501.25138}; unresolved_risk=True.
- Inflation: allocated 8,473.44 (3.51%); verified 0.00, assumption 0.00, qualitative 8,473.44; categories {'direct_balance_sheet': 8473.43750336}; unresolved_risk=True.
- AI infrastructure expenditure: allocated 835.85 (0.35%); verified 0.00, assumption 0.00, qualitative 835.85; categories {'direct_balance_sheet': 835.845271916}; unresolved_risk=True.

## 5. Stress testing
- **Dot-com collapse (historical 2000-2002)** [`dotcom_collapse`]: loss -2,472.01 EUR (-1.03% of NAV); scenario value 243,558.92; methodology A_immediate_mark_to_market; by asset class {'equity': -2888.9262940372064, 'fund': 368.7219680507854, 'corporate_bond': 2757.048269384262, 'money_market': -462.7598233127002, 'crypto': -1835.4146967733939, 'listed_precious_metal': -439.9225699768106, 'equity_etf': 36.61955983910374, 'physical_precious_metal': -7.37874464965013, 'cash': 0.0}; unresolved exposure 0.00.
- **Global financial crisis (historical 2007-2009)** [`global_financial_crisis_2008`]: loss -26,524.88 EUR (-11.00% of NAV); scenario value 267,611.80; methodology A_immediate_mark_to_market; by asset class {'equity': -3896.7156486887375, 'fund': 332.5566657409979, 'corporate_bond': 2216.3140788750184, 'money_market': -250.8054460138047, 'crypto': -24248.314777686068, 'listed_precious_metal': -700.7227512357513, 'equity_etf': 33.380387015807074, 'physical_precious_metal': -10.576153929239977, 'cash': 0.0}; unresolved exposure 0.00.
- **European sovereign debt crisis (historical 2010-2012)** [`european_sovereign_debt_crisis`]: loss -62,166.15 EUR (-25.79% of NAV); scenario value 303,253.06; methodology A_immediate_mark_to_market; by asset class {'equity': -11978.060568022654, 'fund': 260.5441907968122, 'corporate_bond': 1852.6432660025423, 'money_market': -401.69934936681824, 'crypto': -51260.324408354034, 'listed_precious_metal': -661.5642128841639, 'equity_etf': 25.846631838403386, 'physical_precious_metal': -3.5367675208767952, 'cash': 0.0}; unresolved exposure 0.00.
- **COVID crash (historical 2020)** [`covid_crash_2020`]: loss 12,550.09 EUR (5.21% of NAV); scenario value 228,536.82; methodology A_immediate_mark_to_market; by asset class {'equity': -690.3748401469959, 'fund': 192.20787472597593, 'corporate_bond': 1807.1854960338037, 'money_market': -29.139344998080066, 'crypto': 11267.568425352478, 'listed_precious_metal': -16.19353639163703, 'equity_etf': 19.420704808655394, 'physical_precious_metal': -0.5854852099001704, 'cash': 0.0}; unresolved exposure 0.00.
- **2022 inflation and interest-rate shock (historical)** [`inflation_rate_shock_2022`]: loss 33,759.52 EUR (14.00% of NAV); scenario value 207,327.39; methodology A_immediate_mark_to_market; by asset class {'equity': -4071.0504105749374, 'fund': 152.59537496898002, 'corporate_bond': 5144.250921529339, 'money_market': -131.89784035736744, 'crypto': 32475.132437449836, 'listed_precious_metal': 164.85095784536188, 'equity_etf': 18.81387109810085, 'physical_precious_metal': 6.8251469848802895, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 10%** [`equity_decline_10`]: loss 6,044.80 EUR (2.51% of NAV); scenario value 235,042.11; methodology A_immediate_mark_to_market; by asset class {'equity': 5933.7096651916, 'fund': 101.5818, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 9.510732669600001, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 20%** [`equity_decline_20`]: loss 12,089.60 EUR (5.01% of NAV); scenario value 228,997.31; methodology A_immediate_mark_to_market; by asset class {'equity': 11867.4193303832, 'fund': 203.1636, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 19.021465339200002, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 35%** [`equity_decline_35`]: loss 21,156.81 EUR (8.78% of NAV); scenario value 219,930.10; methodology A_immediate_mark_to_market; by asset class {'equity': 20767.9838281706, 'fund': 355.5363, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 33.287564343599996, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 50%** [`equity_decline_50`]: loss 30,224.01 EUR (12.54% of NAV); scenario value 210,862.90; methodology A_immediate_mark_to_market; by asset class {'equity': 29668.548325958003, 'fund': 507.909, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 47.553663348, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Semiconductor sector decline 40%** [`semiconductor_decline_40`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **AI capital expenditure contraction** [`ai_capex_contraction`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 5 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Taiwan supply-chain disruption** [`taiwan_supply_chain_disruption`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price increase 25%** [`oil_increase_25`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology B_fundamental_intrinsic_value; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price increase 50%** [`oil_increase_50`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology B_fundamental_intrinsic_value; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price increase 100%** [`oil_increase_100`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology B_fundamental_intrinsic_value; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price collapse -50%** [`oil_collapse`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology B_fundamental_intrinsic_value; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Interest rates +100bp** [`rates_up_100bp`]: loss 3,738.99 EUR (1.55% of NAV); scenario value 237,347.93; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 3734.6192151435002, 'money_market': 4.3673625000000005, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 2 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Interest rates -100bp** [`rates_down_100bp`]: loss -3,646.77 EUR (-1.51% of NAV); scenario value 244,733.69; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': -3642.4063950165, 'money_market': -4.3673625000000005, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 2 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Credit spreads widen 200bp** [`credit_spread_widening_200bp`]: loss 7,377.03 EUR (3.06% of NAV); scenario value 233,709.89; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 7377.02561016, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Global recession** [`global_recession`]: loss 18,809.86 EUR (7.80% of NAV); scenario value 222,277.05; methodology A_immediate_mark_to_market; by asset class {'equity': 14834.274162979002, 'fund': 253.9545, 'corporate_bond': 3700.0394075958743, 'money_market': -2.1836812500000002, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 23.776831674, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 6 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Stagflation** [`stagflation`]: loss 18,398.78 EUR (7.63% of NAV); scenario value 222,688.14; methodology A_immediate_mark_to_market; by asset class {'equity': 8900.564497787402, 'fund': 152.37269999999998, 'corporate_bond': 9325.021435342875, 'money_market': 6.551043750000001, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 14.2660990044, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 4 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **EUR appreciation 10%** [`eur_appreciation_10`]: loss 14,162.15 EUR (5.87% of NAV); scenario value 226,924.76; methodology A_immediate_mark_to_market; by asset class {'equity': 5362.924241083274, 'fund': 0.0, 'corporate_bond': 8382.983647909092, 'money_market': 0.0, 'crypto': 2.6837461993909093, 'listed_precious_metal': 171.10100212363636, 'equity_etf': 8.646120608727273, 'physical_precious_metal': 0.0, 'cash': 233.8159090909091}; unresolved exposure 0.00.
- **EUR depreciation 10%** [`eur_depreciation_10`]: loss -17,309.30 EUR (-7.18% of NAV); scenario value 258,396.21; methodology A_immediate_mark_to_market; by asset class {'equity': -6554.685183546223, 'fund': 0.0, 'corporate_bond': -10245.868903, 'money_market': 0.0, 'crypto': -3.2801342437000005, 'listed_precious_metal': -209.12344704, 'equity_etf': -10.567480744000001, 'physical_precious_metal': 0.0, 'cash': -285.775}; unresolved exposure 0.00.
- **Gold price correction -15%** [`gold_correction_15`]: loss 290.62 EUR (0.12% of NAV); scenario value 240,796.29; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 282.316653504, 'equity_etf': 0.0, 'physical_precious_metal': 8.300847000000001, 'cash': 0.0}; unresolved exposure 0.00.
- **Cryptocurrency collapse -60%** [`crypto_collapse_60`]: loss 38,809.15 EUR (16.10% of NAV); scenario value 202,277.76; methodology A_immediate_mark_to_market; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 38809.15212491598, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Simultaneous equity and bond decline** [`simultaneous_equity_bond_decline`]: loss 21,421.18 EUR (8.89% of NAV); scenario value 219,665.74; methodology A_immediate_mark_to_market; by asset class {'equity': 11867.4193303832, 'fund': 203.1636, 'corporate_bond': 9325.021435342875, 'money_market': 6.551043750000001, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 19.021465339200002, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 2 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Correlation and liquidity breakdown** [`correlation_liquidity_breakdown`]: loss 45,844.29 EUR (19.02% of NAV); scenario value 195,242.62; methodology A_immediate_mark_to_market; by asset class {'equity': 11867.4193303832, 'fund': 203.1636, 'corporate_bond': 11111.6448253035, 'money_market': 4.3673625000000005, 'crypto': 22638.672072867652, 'listed_precious_metal': 0.0, 'equity_etf': 19.021465339200002, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 2 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Dividend/distribution cut -50% for 2 years** [`cashflow_dividend_cut`]: loss 0.00 EUR (0.00% of NAV); scenario value 241,086.91; methodology C_multi_period_cashflow; by asset class {'equity': 0.0, 'fund': 0.0, 'corporate_bond': 0.0, 'money_market': 0.0, 'crypto': 0.0, 'listed_precious_metal': 0.0, 'equity_etf': 0.0, 'physical_precious_metal': 0.0, 'cash': 0.0}; unresolved exposure 228,014.94.
  - Unresolved stress risks: 15 items, exposure 228,014.94; unquantified exposure is NOT assumed to have zero impact.

## 6. Liquidity and survivability
- Immediately available cash 10,071.98; settled 12,571.98; unsettled 500.00; reserved 2,000.00; locked 500.00; by broker {'DU1234567': 8435.19, 'ETORO123': 1402.7849999999999, 'GEN_GBP': 234.0}; by currency {'EUR': 7500.0, 'USD': 2337.975, 'GBP': 234.0}.
- Liquidatable horizons: 1d net 10,781.68 (cost 4.04); 5d net 105,657.32 (cost 239.15); 30d net 105,657.32 (cost 239.15).
- Locked/restricted positions 122,118.46; forced-sale exposure 0.00; penalty 0.00; requirement 5,000.00; shortfall after forced sale 0.00; can meet requirement/withdrawal=True.
- Liquidity under stress (correlation_liquidity_breakdown): stress drawdown 19.02% vs configured max tolerable 35.00%; breached=False; stress cash remaining 15,435.16; stress forced-sale exposure 0.00.
- Max tolerable drawdown is a configurable test preference, not a universal preference or hardcoded rule.

## 7. Data quality and unresolved risks
- [error] broker_reconciliation_discrepancy: Account DU1234567 computed total 171507.32444872 vs broker total 27294.74 (EUR); difference 144212.58444872
- [error] broker_reconciliation_discrepancy: Account ETORO123 computed total 3547.3233084453 vs broker total 6826.887 (USD); difference -3279.5636915546997
- [info] analysis_not_available: Company analysis not linked for 7 tickers (not required for inventory): ['GLD', 'MMF1', 'PRIV', 'SPY', 'UL', 'USTEST', 'VWCE']
- [warning] unresolved_stress_risk: ai_capex_contraction: 5 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: rates_up_100bp: 2 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: rates_down_100bp: 2 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: global_recession: 6 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: stagflation: 4 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: simultaneous_equity_bond_decline: 2 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: correlation_liquidity_breakdown: 2 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: cashflow_dividend_cut: 15 unresolved stress exposures totaling 228014.9373171653 EUR; not assumed zero impact.
- [warning] qualitative_or_assumption_factor_exposure: ai_infrastructure_capex: exposure 835.845271916 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: consumer_demand: exposure 59612.176706696 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: interest_rates: exposure 107483.53262700001 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: dynamic:crypto: exposure 64681.920208193296 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: inflation: exposure 8473.43750336 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- Read-only portfolio risk and stress analysis; no portfolio optimization, allocation recommendation or trade execution.
- Historical portfolio performance is actual only when imported snapshot history supports reconstruction; otherwise it is explicitly labelled hypothetical current-holdings performance.
- Stress outputs distinguish immediate mark-to-market (A), fundamental intrinsic-value (B) and multi-period cash-flow (C) effects and reconcile methodologies rather than blindly adding them.
- Unreliable/refused intrinsic valuations are excluded from authoritative fundamental risk inputs; unquantified exposures are reported as unresolved and never assumed to have zero impact.

## Visualizations
- ![$correlation_heatmap.svg](docs/audit/m7_1_visuals_existing/correlation_heatmap.svg)
- ![$drawdown_chart.svg](docs/audit/m7_1_visuals_existing/drawdown_chart.svg)
- ![$risk_contributions.svg](docs/audit/m7_1_visuals_existing/risk_contributions.svg)
- ![$scenario_comparison.svg](docs/audit/m7_1_visuals_existing/scenario_comparison.svg)
