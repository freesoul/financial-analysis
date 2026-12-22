# Portfolio Risk Report — diversified-risk-demo
- As of: **2026-12-22**; base currency **EUR**; current portfolio value **91,343.20 EUR**.
- Read-only risk analysis only. No optimization, allocation recommendation, or trade execution is produced.

## 1. Current allocation and hidden concentration
- crypto: 16,188.25 (17.72%)
- government_bond: 15,206.96 (16.65%)
- equity: 12,370.49 (13.54%)
- cash: 12,364.88 (13.54%)
- corporate_bond: 8,214.82 (8.99%)
- money_market: 6,987.78 (7.65%)
- short_duration: 6,680.45 (7.31%)
- fund: 6,094.91 (6.67%)
- listed_precious_metal: 6,013.18 (6.58%)
- reit: 1,188.29 (1.30%)
- physical_precious_metal: 33.20 (0.04%)
- Economic factor concentration HHI: 0.2988; effective factors: 3.35; issuer HHI: 0.0916.
- Unmapped economic exposure: 0.00 (0.00%); unmapped is explicit and not assumed zero risk.
- Diversification quality: diversification ratio 1.369; effective number of bets 1.50; correlation coverage 334 observations; excluded weight 0.0000.
- Largest risk contributors (component risk contributions reconcile to portfolio volatility):
  - manual_eth_eur: 81.35% of portfolio volatility
  - xetra_vwce_eur: 3.95% of portfolio volatility
  - nyse_arca_ief_usd: 2.71% of portfolio volatility
  - nyse_dal_usd: 2.30% of portfolio volatility
  - nyse_arca_gld_usd: 2.11% of portfolio volatility
  - nyse_xom_usd: 1.74% of portfolio volatility
  - nasdaq_lqd_usd: 1.69% of portfolio volatility
  - nyse_tsm_adr_usd: 1.21% of portfolio volatility
  - Reconciliation sum: 1.000000 (target 1.0).
- Stress-period correlation increases (diversification benefits weakening):
  - dotcom_2000_2002: nyse_arca_sgov_usd|xetra_mmf1_eur 0.05→0.32; nyse_arca_ief_usd|xetra_mmf1_eur 0.05→0.28
  - gfc_2007_2009: manual_eth_eur|otc_priv_chf -0.13→0.50; crypto_btc_usd|nyse_arca_gld_usd 0.06→0.43
  - euro_sovereign_2010_2012: crypto_btc_usd|manual_eth_eur 0.03→0.31; nyse_arca_gld_usd|nyse_xom_usd 0.19→0.45
  - inflation_rates_2022: crypto_btc_usd|nyse_arca_gld_usd 0.06→0.72; manual_eth_eur|manual_xau_physical_eur 0.07→0.72

## 2. Historical portfolio performance
- Basis: **actual_historical_portfolio**; actual_history=True; hypothetical_current_holdings=False.
- Limitation: Actual historical performance reconstructed from imported statement snapshots and dated transactions; intra-period flow timing approximated at period end for TWR.
- Period 2024-02-28 to 2026-11-28; TWR 15.74%; MWR/XIRR 8.57%; benchmark 27.88%; excess -12.14%.
- Gains/flows: realized 75.45; unrealized 22,302.21; dividends/distributions 554.10; fees 83.00; financing 12.00; contributions 30,000.00; withdrawals -2,000.00.
- Local-currency total return 34.48%; base-currency total return 15.74%; FX contribution -13.94%.

## 3. Risk metrics
- Status ok; sample 33 observations (minimum 24); volatility standard error approx 0.010545378027177626.
- Annualized volatility: 8.57%
- Downside volatility: 0.057
- Maximum drawdown: -11.90% (recovery periods: None; recovery: False)
- Historical VaR: 5.17% at 95% confidence
- CVaR/Expected Shortfall: 5.86% at 95% confidence
- Beta vs benchmark: 0.302
- Sharpe ratio: 0.318
- Sortino ratio: 0.476
- Calmar ratio: 0.459
- Tracking error: 0.113
- Information ratio: -0.349

## 4. Economic factor look-through
- Interest rates: allocated 44,460.73 (48.67%); verified 0.00, assumption 0.00, qualitative 44,460.73; categories {'direct_balance_sheet': 44460.73238496}; unresolved_risk=True.
- dynamic:crypto: allocated 16,188.25 (17.72%); verified 0.00, assumption 0.00, qualitative 16,188.25; categories {'direct_balance_sheet': 16188.251128693199}; unresolved_risk=True.
- Inflation: allocated 12,228.82 (13.39%); verified 0.00, assumption 0.00, qualitative 12,228.82; categories {'direct_balance_sheet': 12228.8204784}; unresolved_risk=True.
- AI infrastructure expenditure: allocated 7,524.24 (8.24%); verified 0.00, assumption 0.00, qualitative 7,524.24; categories {'indirect_fund': 6094.908, 'direct_balance_sheet': 1429.3295832725998}; unresolved_risk=True.
- Consumer demand: allocated 5,180.43 (5.67%); verified 0.00, assumption 784.50, qualitative 4,395.92; categories {'customer': 784.5045032666667, 'direct_balance_sheet': 4395.9215330976}; unresolved_risk=True.
- Oil and energy: allocated 4,513.15 (4.94%); verified 1,472.07, assumption 784.50, qualitative 2,256.58; categories {'revenue': 4513.153334303333}; unresolved_risk=True.
- Foreign exchange: allocated 623.79 (0.68%); verified 0.00, assumption 0.00, qualitative 623.79; categories {'direct_balance_sheet': 623.7919811214}; unresolved_risk=True.
- Semiconductor demand and capacity: allocated 623.79 (0.68%); verified 0.00, assumption 623.79, qualitative 0.00; categories {'customer': 623.7919811214}; unresolved_risk=True.

## 5. Stress testing
- **Dot-com collapse (historical 2000-2002)** [`dotcom_collapse`]: loss -820.37 EUR (-0.90% of NAV); scenario value 92,163.57; methodology A_immediate_mark_to_market; by asset class {'fund': 2212.3318083047125, 'equity': 2970.3411879009836, 'government_bond': -2110.5072787186605, 'corporate_bond': -1127.0576327350425, 'short_duration': -902.632621374098, 'money_market': -370.2078586501601, 'physical_precious_metal': -4.427246789790078, 'listed_precious_metal': -1405.5140139492657, 'crypto': -448.53384995430395, 'reit': 365.8414426097488, 'cash': 0.0}; unresolved exposure 0.00.
- **Global financial crisis (historical 2007-2009)** [`global_financial_crisis_2008`]: loss -12,516.11 EUR (-13.70% of NAV); scenario value 103,859.31; methodology A_immediate_mark_to_market; by asset class {'fund': 1995.3399944459875, 'equity': 1907.7507473558926, 'government_bond': -6930.973576720169, 'corporate_bond': -1333.5525311832328, 'short_duration': -31.620074908117548, 'money_market': -200.64435681104376, 'physical_precious_metal': -6.345692357543987, 'listed_precious_metal': -2238.747711459425, 'crypto': -6055.209209971592, 'reit': 377.8937005395413, 'cash': 0.0}; unresolved exposure 0.00.
- **European sovereign debt crisis (historical 2010-2012)** [`european_sovereign_debt_crisis`]: loss -12,053.28 EUR (-13.20% of NAV); scenario value 103,396.48; methodology A_immediate_mark_to_market; by asset class {'fund': 1563.2651447808732, 'equity': 999.5739346223006, 'government_bond': 259.4836094839292, 'corporate_bond': 93.06958020159463, 'short_duration': 42.2397136929735, 'money_market': -321.3594794934546, 'physical_precious_metal': -2.122060512526077, 'listed_precious_metal': -2113.639617046749, 'crypto': -12811.339697117293, 'reit': 237.54993406502118, 'cash': 0.0}; unresolved exposure 0.00.
- **COVID crash (historical 2020)** [`covid_crash_2020`]: loss 7,226.58 EUR (7.91% of NAV); scenario value 84,116.63; methodology A_immediate_mark_to_market; by asset class {'fund': 1153.2472483558556, 'equity': 2141.1415980123493, 'government_bond': 276.1495945865917, 'corporate_bond': 528.3758906019256, 'short_duration': 124.98494332355844, 'money_market': -23.311475998464054, 'physical_precious_metal': -0.35129112594010226, 'listed_precious_metal': -51.736928012225, 'crypto': 2816.886112854627, 'reit': 261.19223988316764, 'cash': 0.0}; unresolved exposure 0.00.
- **2022 inflation and interest-rate shock (historical)** [`inflation_rate_shock_2022`]: loss 18,495.04 EUR (20.25% of NAV); scenario value 72,848.16; methodology A_immediate_mark_to_market; by asset class {'fund': 915.5722498138803, 'equity': 1107.4645734233509, 'government_bond': 4451.843709001358, 'corporate_bond': 2988.0400005745523, 'short_duration': 278.5625221193288, 'money_market': -105.51827228589397, 'physical_precious_metal': 4.095088190928174, 'listed_precious_metal': 526.6843469222988, 'crypto': 8118.22559060189, 'reit': 210.0741459172456, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 10%** [`equity_decline_10`]: loss 1,976.26 EUR (2.16% of NAV); scenario value 89,366.94; methodology A_immediate_mark_to_market; by asset class {'fund': 609.4908, 'equity': 1247.943472487334, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 118.829065266, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 20%** [`equity_decline_20`]: loss 3,952.53 EUR (4.33% of NAV); scenario value 87,390.68; methodology A_immediate_mark_to_market; by asset class {'fund': 1218.9816, 'equity': 2495.886944974668, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 237.658130532, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 35%** [`equity_decline_35`]: loss 6,916.92 EUR (7.57% of NAV); scenario value 84,426.28; methodology A_immediate_mark_to_market; by asset class {'fund': 2133.2178, 'equity': 4367.802153705668, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 415.901728431, 'cash': 0.0}; unresolved exposure 0.00.
- **Global equity decline 50%** [`equity_decline_50`]: loss 9,881.32 EUR (10.82% of NAV); scenario value 81,461.89; methodology A_immediate_mark_to_market; by asset class {'fund': 3047.454, 'equity': 6239.71736243667, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 594.14532633, 'cash': 0.0}; unresolved exposure 0.00.
- **Semiconductor sector decline 40%** [`semiconductor_decline_40`]: loss 3.86 EUR (0.00% of NAV); scenario value 91,339.34; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 3.8618253500293536, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **AI capital expenditure contraction** [`ai_capex_contraction`]: loss 1.93 EUR (0.00% of NAV); scenario value 91,341.27; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 1.9309126750146768, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 2 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Taiwan supply-chain disruption** [`taiwan_supply_chain_disruption`]: loss 2.90 EUR (0.00% of NAV); scenario value 91,340.31; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 2.896369012522015, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price increase 25%** [`oil_increase_25`]: loss -55.73 EUR (-0.06% of NAV); scenario value 91,398.94; methodology B_fundamental_intrinsic_value; by asset class {'fund': 0.0, 'equity': -55.730448782735394, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price increase 50%** [`oil_increase_50`]: loss -111.46 EUR (-0.12% of NAV); scenario value 91,454.67; methodology B_fundamental_intrinsic_value; by asset class {'fund': 0.0, 'equity': -111.46089756547079, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price increase 100%** [`oil_increase_100`]: loss -222.92 EUR (-0.24% of NAV); scenario value 91,566.13; methodology B_fundamental_intrinsic_value; by asset class {'fund': 0.0, 'equity': -222.92179513094158, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Oil price collapse -50%** [`oil_collapse`]: loss 111.46 EUR (0.12% of NAV); scenario value 91,231.74; methodology B_fundamental_intrinsic_value; by asset class {'fund': 0.0, 'equity': 111.46089756547079, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Interest rates +100bp** [`rates_up_100bp`]: loss 1,939.16 EUR (2.12% of NAV); scenario value 89,404.04; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 0.0, 'government_bond': 1193.74599766755, 'corporate_bond': 735.2262730056001, 'short_duration': 6.697151280588, 'money_market': 3.4938900000000004, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 5 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Interest rates -100bp** [`rates_down_100bp`]: loss -1,758.75 EUR (-1.93% of NAV); scenario value 93,101.95; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 0.0, 'government_bond': -1087.29730997745, 'corporate_bond': -661.2929047704, 'short_duration': -6.663749029812001, 'money_market': -3.4938900000000004, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 5 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Credit spreads widen 200bp** [`credit_spread_widening_200bp`]: loss 1,327.73 EUR (1.45% of NAV); scenario value 90,015.47; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 0.0, 'government_bond': 0.0, 'corporate_bond': 1314.370990848, 'short_duration': 13.3609003104, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Global recession** [`global_recession`]: loss 4,328.48 EUR (4.74% of NAV); scenario value 87,014.73; methodology A_immediate_mark_to_market; by asset class {'fund': 1523.727, 'equity': 2413.805334332388, 'government_bond': -556.9547409499875, 'corporate_bond': 645.8901197214, 'short_duration': 6.684625436547, 'money_market': -1.7469450000000002, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 297.072663165, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 6 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Stagflation** [`stagflation`]: loss 6,604.66 EUR (7.23% of NAV); scenario value 84,738.54; methodology A_immediate_mark_to_market; by asset class {'fund': 914.2362, 'equity': 1871.915208731001, 'government_bond': 1830.5372543851122, 'corporate_bond': 1787.7499180206, 'short_duration': 16.738702920123, 'money_market': 5.240835000000001, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 178.24359789899998, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 7 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **EUR appreciation 10%** [`eur_appreciation_10`]: loss 4,744.47 EUR (5.19% of NAV); scenario value 86,598.73; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 1124.5902651075455, 'government_bond': 1382.450489481818, 'corporate_bond': 746.8016993454545, 'short_duration': 607.3136504727273, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 546.6526900363638, 'crypto': 2.2864889721090913, 'reit': 108.02642296909092, 'cash': 226.35227272727272}; unresolved exposure 0.00.
- **EUR depreciation 10%** [`eur_depreciation_10`]: loss -5,798.80 EUR (-6.35% of NAV); scenario value 97,142.01; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': -1374.4992129092225, 'government_bond': -1689.6617093666666, 'corporate_bond': -912.7576325333333, 'short_duration': -742.2722394666667, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': -668.1310656000002, 'crypto': -2.794597632577778, 'reit': -132.03229474, 'cash': -276.65277777777777}; unresolved exposure 0.00.
- **Gold price correction -15%** [`gold_correction_15`]: loss 906.96 EUR (0.99% of NAV); scenario value 90,436.25; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 0.0, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 4.9805082, 'listed_precious_metal': 901.9769385600001, 'crypto': 0.0, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Cryptocurrency collapse -60%** [`crypto_collapse_60`]: loss 9,712.95 EUR (10.63% of NAV); scenario value 81,630.25; methodology A_immediate_mark_to_market; by asset class {'fund': 0.0, 'equity': 0.0, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 9712.950677215918, 'reit': 0.0, 'cash': 0.0}; unresolved exposure 0.00.
- **Simultaneous equity and bond decline** [`simultaneous_equity_bond_decline`]: loss 7,592.79 EUR (8.31% of NAV); scenario value 83,750.41; methodology A_immediate_mark_to_market; by asset class {'fund': 1218.9816, 'equity': 2495.886944974668, 'government_bond': 1830.5372543851122, 'corporate_bond': 1787.7499180206, 'short_duration': 16.738702920123, 'money_market': 5.240835000000001, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 237.658130532, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 5 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Correlation and liquidity breakdown** [`correlation_liquidity_breakdown`]: loss 12,885.31 EUR (14.11% of NAV); scenario value 78,457.90; methodology A_immediate_mark_to_market; by asset class {'fund': 1218.9816, 'equity': 2495.886944974668, 'government_bond': 1193.74599766755, 'corporate_bond': 2049.5972638536, 'short_duration': 20.058051590988, 'money_market': 3.4938900000000004, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 5665.88789504262, 'reit': 237.658130532, 'cash': 0.0}; unresolved exposure 0.00.
  - Unresolved stress risks: 5 items, exposure 0.00; unquantified exposure is NOT assumed to have zero impact.
- **Dividend/distribution cut -50% for 2 years** [`cashflow_dividend_cut`]: loss 174.01 EUR (0.19% of NAV); scenario value 91,169.20; methodology C_multi_period_cashflow; by asset class {'fund': 0.0, 'equity': 133.74572354605596, 'government_bond': 0.0, 'corporate_bond': 0.0, 'short_duration': 0.0, 'money_market': 0.0, 'physical_precious_metal': 0.0, 'listed_precious_metal': 0.0, 'crypto': 0.0, 'reit': 40.261699754049374, 'cash': 0.0}; unresolved exposure 71,244.80.
  - Unresolved stress risks: 12 items, exposure 71,244.80; unquantified exposure is NOT assumed to have zero impact.

## 6. Liquidity and survivability
- Immediately available cash 12,364.88; settled 12,364.88; unsettled 0.00; reserved 0.00; locked 0.00; by broker {'BROKER_EUR': 8875.0, 'BROKER_USD': 2489.875, 'EXTERNAL_CRYPTO': 1000.0}; by currency {'EUR': 9875.0, 'USD': 2489.875}.
- Liquidatable horizons: 1d net 52,851.25 (cost 186.76); 5d net 74,322.03 (cost 227.17); 30d net 74,354.57 (cost 227.83).
- Locked/restricted positions 4,395.92; forced-sale exposure 0.00; penalty 0.00; requirement 5,000.00; shortfall after forced sale 0.00; can meet requirement/withdrawal=True.
- Liquidity under stress (inflation_rate_shock_2022): stress drawdown 20.25% vs configured max tolerable 35.00%; breached=False; stress cash remaining 46,131.43; stress forced-sale exposure 0.00.
- Max tolerable drawdown is a configurable test preference, not a universal preference or hardcoded rule.

## 7. Data quality and unresolved risks
- [info] missing_isin: 7 listed/fund/bond positions lack ISIN
- [info] analysis_not_available: Company analysis not linked for 11 tickers (not required for inventory): ['ETH', 'GLD', 'IEF', 'LQD', 'MMF1', 'MSFT', 'PRIV', 'SGOV', 'VNQ', 'VWCE', 'XAU_PHYSICAL']
- [warning] unresolved_stress_risk: ai_capex_contraction: 2 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: rates_up_100bp: 5 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: rates_down_100bp: 5 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: global_recession: 6 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: stagflation: 7 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: simultaneous_equity_bond_decline: 5 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: correlation_liquidity_breakdown: 5 unresolved stress exposures totaling 0.0 EUR; not assumed zero impact.
- [warning] unresolved_stress_risk: cashflow_dividend_cut: 12 unresolved stress exposures totaling 71244.7974557634 EUR; not assumed zero impact.
- [warning] qualitative_or_assumption_factor_exposure: ai_infrastructure_capex: exposure 7524.2375832726 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: oil_energy: exposure 4513.153334303333 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: consumer_demand: exposure 5180.426036364267 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: fx: exposure 623.7919811214 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: semiconductor_demand_capacity: exposure 623.7919811214 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: interest_rates: exposure 44460.73238496 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: inflation: exposure 12228.8204784 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- [warning] qualitative_or_assumption_factor_exposure: dynamic:crypto: exposure 16188.251128693199 includes qualitative/assumption sensitivity; treated as unresolved risk in stress where no quantitative sensitivity is available.
- Read-only portfolio risk and stress analysis; no portfolio optimization, allocation recommendation or trade execution.
- Historical portfolio performance is actual only when imported snapshot history supports reconstruction; otherwise it is explicitly labelled hypothetical current-holdings performance.
- Stress outputs distinguish immediate mark-to-market (A), fundamental intrinsic-value (B) and multi-period cash-flow (C) effects and reconcile methodologies rather than blindly adding them.
- Unreliable/refused intrinsic valuations are excluded from authoritative fundamental risk inputs; unquantified exposures are reported as unresolved and never assumed to have zero impact.

## Visualizations
- ![$correlation_heatmap.svg](docs/audit/m7_1_visuals_diversified/correlation_heatmap.svg)
- ![$drawdown_chart.svg](docs/audit/m7_1_visuals_diversified/drawdown_chart.svg)
- ![$risk_contributions.svg](docs/audit/m7_1_visuals_diversified/risk_contributions.svg)
- ![$scenario_comparison.svg](docs/audit/m7_1_visuals_diversified/scenario_comparison.svg)
