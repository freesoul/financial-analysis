# Production Hardcoding Audit — `invest analyze` Execution Path

**Scope:** `cli.py:_handle_analyze` → `analysis/orchestrator.py:analyze_ticker` and all callees (acquisition, market data, forecasting, dependencies, valuation, red flags, conditions, reporting). Worktree `feat/dehardcode-analyze`, read-only audit.

**Classification key:** 1 Mathematical invariant (keep) · 2 Validated financial methodology (keep) · 3 Configurable policy (move to config) · 4 Provider-specific technical mapping (keep, isolate) · 5 Observable input requiring dynamic acquisition (replace with provider fetch) · 6 Economic interpretation requiring AI assistance (replace with evidence-grounded AI) · 7 Unjustified hardcoding requiring removal (TARGET) · 8 Test fixture/demonstration only (must not be reachable from production; if reachable, reclassified 7).

**Reachability notes:**
- `dependencies/research_workflow.py` 5-company templates are NOT reachable from `analyze` (only `drivers-research`). Only `_normalize_estimation_payload` is shared and is generic.
- `cases/valuation_report.py` and `portfolio/factors.py:_sector_default` are NOT reachable from `analyze`.
- `analyze` DOES reach fixture-based conditions: `analysis/evidence.py:426` calls `build_conditions_case_report(fixtures=…)` → recorded FRED/sector-price/TSMC/Ferrari files. Reclassified 8→7.

---

## 1. CLI / Orchestrator

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| orchestrator.py:41 | `DEPTH_HORIZONS = {"quick": 5, ...}` | Forecast horizon per depth | 3 | Fixed horizons may mismatch cycle length. | low |
| orchestrator.py:380,386; stock_valuation.py:261 | `budget_eur: float = 5.0` | AI budget defaults | 3 | Budget caps research depth. | low |
| orchestrator.py:105-109; stock_valuation.py:83-87 | `cost_of_capital_data.json` | Damodaran/rf snapshot from static fixture (only USD/EUR rf) | 5 | Non-USD/EUR issuers get absent rf/country premia. | high |
| orchestrator.py:638-640 | `{"beta": 1.0, ...}` | Beta=1.0 silent fallback | 7 | Misprices WACC when beta regression fails. | med |
| orchestrator.py:118 | `"tax_rate": 0.21` | Peer tax 21% | 7 | Wrong peer relevering for non-US peers. | med |
| orchestrator.py:705 | `not -0.05 <= value <= 0.08` | AI terminal-growth band | 3 | Rejects legit outside-band growth. | low |
| cli.py:1887 | `stability_tickers = tickers[:3]` | Stability coverage cap | 3 | Arbitrary multi-ticker limit. | low |

## 2. Upstream Acquisition

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| acquisition.py:17-34 | `if "pharmaceutical" in desc ...` | `_sector_from_sic` keyword+SIC→sector, default Industrials | 7 | Unseen industries bucketed wrongly → bad peers/beta/conditions. | med |
| acquisition.py:37-96 | `us_states = {"AL",...}`; `return desc or "United States"` | US-state set + US country default | 7 | Foreign issuers default to US domicile. | med |
| acquisition.py:99-101 | `0.67 * raw_beta + 0.33` | Blume shrinkage | 2 | Published method; keep with citation. | low |
| acquisition.py:107,276 | `f"{ticker.upper()}.US"` | `.US` suffix forced | 7 | Non-US listings fetch wrong series. | high |
| acquisition.py:113,117,306,345 | `"SPY.US"` | SPY universal benchmark | 3 | US benchmark for all issuers. | med |
| acquisition.py:140 | `"price_currency": "USD"` | EODHD currency asserted USD | 7 | Mislabels price currency. | high |
| acquisition.py:155 | `snapshot.get("price_currency") or "USD"` | USD default | 7 | Silent USD for unseen listings. | high |
| acquisition.py:435-436 | `anchor_name = "market_beta_1.0"` | Beta anchor 1.0 | 7 | Silent beta-1.0 pricing. | med |
| acquisition.py:320-349,428,446,471 | reliability bands `0.15/0.35/0.65/0.85`, `±0.25` | Beta selection policy | 3 | Unvalidated per-market. | low |

## 3. Market Data / Financials Extraction (`valuation/data.py`, `analysis/financials.py`, `analysis/peers.py`)

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| data.py:321 | `unit in {"USD","EUR","TWD"}` | `_to_millions` scale set | 7 | JPY/GBP facts unscaled (×10⁶). | med |
| data.py:424,731 | `reporting_currency: str = "USD"` | USD default | 7 | Wrong unit filter. | med |
| data.py:682,693,703 | `currency="USD"` / `profile.get("currency") or "USD"` | Snapshot currency USD | 7 | Mislabeled snapshot. | high |
| data.py:699 | `profile.get("country") or "United States"` | Country US default | 7 | US CRP for unknown domicile. | med |
| data.py:423,730 | `forms = ("10-K","20-F","40-F")` | SEC form allowlist | 4 | Provider mapping. | low |
| financials.py:23-31 | `("EUR","USD"): ("DEXUSEU",...)` ×9 | Fixed FX-pair table | 5 | No FX for other currencies. | med |
| financials.py:764-769 | `currency = "USD"`; `NT$`/`€` only | 20-F currency detection | 7 | Other currencies parsed as USD million. | med |
| financials.py:797-798 | `tax_rate = 0.17` | Out-of-range tax replaced 17% | 7 | Fabricated tax into NOPAT/WACC. | high |
| peers.py:78 | `.../us-gaap/{tag}/USD/CY2025.json` | XBRL frames USD CY2025 | 7 | Stale year; fails non-USD/later frames. | high |
| peers.py:136 | `eod(f"{ticker}.US", ...)` | Peer `.US` suffix | 7 | Foreign peers wrong series. | med |
| peers.py:348-350 | `0.32*industry + 0.16*sector ...` | Peer similarity weights | 3 | Unvalidated weights. | low |

## 4. Forecasting Fallbacks / Archetype / Country (`cases/stock_valuation.py`)

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| stock_valuation.py:38-80 | `revenue_growth_shift_y1: -0.03 ...` | GENERIC_SCENARIOS overlays | 3 | One-size shocks for all models. | med |
| stock_valuation.py:105 | `_clip(start_growth, -0.05, 0.20)` | Revenue-CAGR clip | 3 | Truncates hyper/decline growth. | low |
| stock_valuation.py:108 | `start_growth = 0.04` | Growth fallback 4% | 7 | Fabricated anchor. | med |
| stock_valuation.py:110 | `terminal_growth = 0.03 if start_growth >= 0.03 else 0.025` | Terminal g 3%/2.5% | 7 | Dominates terminal value. | high |
| stock_valuation.py:125 | `margin = 0.10` | Margin fallback 10% | 7 | Fabricated margin. | med |
| stock_valuation.py:129-130 | `tax_rate = 0.21` | Cash-tax fallback 21% | 7 | US default globally. | med |
| stock_valuation.py:136,140 | `else 0.05` | D&A / capex 5% | 7 | Wrong for asset-light/heavy. | med |
| stock_valuation.py:149-152 | `nwc_ratio = 0.02` | NWC 2% | 7 | Fabricated WC intensity. | med |
| stock_valuation.py:154-156 | `else 0.0` (SBC) | SBC 0% | 7 | Understates dilution. | low |
| stock_valuation.py:166 | `terminal_roi = 0.12` | Terminal ROIC 12% | 7 | Fabricated driver. | med |
| stock_valuation.py:179 | `[0.0] * horizon` | Zero dilution | 7 | Overstates per-share value. | low |
| stock_valuation.py:188-198 | `if "bank" in industry ...` | `_classify_archetype` substring | 7 | Misclassification → wrong/refused model. | med |
| stock_valuation.py:203-233 | `aliases = {"USA": ...}` | Country alias table | 4 | Incomplete (29 codes). | low |
| stock_valuation.py:238-240 | `fallback = "United States"` | Unknown country → 100% US | 7 | Wrong CRP for unlisted domicile. | high |
| stock_valuation.py:367-370 | `beta = 1.0` | Beta 1.0 fallback | 7 | Misprices WACC. | med |

## 5. Cost of Capital (`valuation/inputs.py`)

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| inputs.py:317-318 | `or 0.21`; `min(0.35, max(0.0, ...))` | Tax 21% + clamp [0,0.35] | 7 | High-tax jurisdictions clamped silently. | high |
| inputs.py:268-269 | `spread = 0.025` | 250bp when coverage missing | 7 | Fabricated debt cost. | med |
| inputs.py:270-279 | `>=12x -> 0.008 ... <2x -> 0.060` | Synthetic spread table | 2 | Damodaran-style; cite. | low |
| inputs.py:380-382 | `rf + 0.012` | Financial/REIT rf+120bp | 7 | One spread for all banks/REITs. | med |
| inputs.py:56,290-292 | `("bank","insurer","insurance","financial")` | `_is_financial` tokens | 7 | Misses/false-positives. | med |
| inputs.py:309-312 | `{"United States": 1.0} if currency == "USD"` | USD→100% US exposure | 7 | USD reporters priced as US-risk. | high |
| inputs.py:405,416 | `country_risk_reflected_in_cash_flows=False` | CRP policy hardcoded | 7 | Double/under-count risk. | med |
| inputs.py:362-369 | `rel_diff > 0.35`; `own_weight 0.67/0.50` | Beta blend rules | 3 | Arbitrary weights. | low |
| cost_of_capital.py:14-24 | `1.0 + (1.0 - tax) * de` | Hamada | 2 | Standard. | low |

## 6. Valuation Engine / Specialized / Library / Methods

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| engine.py:716 | `float(reit.get("recurring_capex", 1.238))` | REIT recurring capex 1.238 | 7 | VICI-scale default on every REIT. | high |
| engine.py:717 | `computed_ffo = net_income  # VICI ...` | FFO ≡ net income (VICI) | 7 | Ignores RE D&A for all REITs. | high |
| engine.py:727,729,735-738,725 | single-segment NOI proxy; `other_assets=0.0`; zeroed D&A/gains/SL-rent; AFFO plug | REIT reconciliation fabricated | 7 | AFFO bridge is a plug. | med |
| engine.py:775,779 | `[0.065,0.07,0.075]`; `[10,12,14]` | Sensitivity grids | 3 | Fixed grids. | low |
| engine.py:944-949 | `if "bank" in archetype` / `if "reit" ...` | Substring dispatch | 7 | Insurer/commodity fall through. | med |
| engine.py:134 | `("high-growth" in archetype_lower ...)` | High-growth string trigger | 7 | Fires on wording, not economics. | med |
| library.py (17×) | `payload.get("currency", ... "USD")` | USD defaults | 7 | Mislabels template outputs. | med |
| methods.py:200,250-251 | `cash_tax_rate, [0.21]` | Tax 21% defaults | 7 | Silent 21%. | med |
| methods.py:239 | `nominal_growth_ceiling=0.055` | Nominal-growth ceiling 5.5% | 7 | Unrelated to currency/inflation. | med |
| specialized.py:33,62,198 | capital floor 8%, NPL 8%/coverage 60%, occupancy 85% | Model pass bands | 2/3 | Regulatory/policy. | low |
| forecasting.py:191-192 | `terminal_growth_outside_-5pct_to_8pct` | AI terminal band | 3 | Policy. | low |

## 7. AI Forecast Evidence (`valuation/forecast_ai.py`)

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| forecast_ai.py:73 | `record["company_id"] in {"xom",...}` | 5-company evidence allowlist | 7 | Unseen companies lose research evidence. | high |
| forecast_ai.py:76-98 | MSFT excerpt branch, fixed dates, `sha256 ""` | Microsoft fixture evidence at runtime | 7 | Company-specific evidence in production. | high |

## 8. Conditions / Sectors / Evidence (`conditions/sectors.py`, `cases/conditions_case.py`, `analysis/evidence.py`)

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| sectors.py:13-36 | `SERIES_INDICATOR_META ... "United States"` | All series geography US | 7 | Non-US sectors priced off US data. | med |
| sectors.py:46-58,61-105 | `SECTOR_PROXIES`; `SECTOR_OPERATING_SERIES` | US ETF/FRED sector maps | 4 | US-only coverage. | low |
| sectors.py:451-466 | `_filing_indicator("TSMC Q2 ...")` | TSMC filing proxy as IT signal | 7 | One company drives sector call. | high |
| sectors.py:460-467 | `_filing_indicator("Ferrari FY ...")` | Ferrari proxy | 7 | Same. | high |
| sectors.py:438 | `prices.get("SPY.US", [])` | SPY benchmark | 3 | US benchmark. | med |
| sectors.py:405-409 | `"reporting_conversion": "EUR"` | USD→EUR basis | 7 | EUR-centric. | med |
| sectors.py:149 | `max(0.1, min(0.9, 0.5 + value))` | Filing-proxy score clamp | 7 | Invented score. | med |
| conditions_case.py:62-190 | fixture files (`mops_tsmc_2026q2.json`, `ferrari_esef_2025.json`, `sector_prices.json`, `fred_macro.json`) | Conditions built from fixtures, reached via evidence.py:426 | 7 | Stale recorded panels presented as live. | high |
| evidence.py:19-30 | `FRED_SERIES_ALLOWED = {10 series}` | FRED allowlist | 5 | Unseen exposures can't be fetched. | med |
| evidence.py:42-52 | `ROUTE_CATALOG` | Route catalog | 4 | Provider mapping. | low |

## 9. Dependencies

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| analysis/dependencies.py:28-32 | factor catalog (Brent, DEXUSEU, DTWEXBGS ...) | Fixed generic factor catalog | 5 | Unseen drivers lack series. | med |
| research_workflow.py:* | 5-company templates | Not reachable from analyze | 8 | — | low |

## 10. Company Research & Red Flags

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| research.py:17-39 | `BUSINESS_KEYWORDS = (...,"chip","gpu")` | Tech-tilted evidence filter | 7 | Unseen models under-evidenced. | med |
| research.py:40-56 | `RISK_KEYWORDS = (...)` | Keyword risk flagging | 6 | Presence ≠ materiality. | med |
| research.py:71-78 | `if sector is None: sector = sectors[0]` | Sector substring + first fallback | 7 | Wrong conditions attached. | high |
| research.py:60-67 | `region = ... or "United States"` | Region US default + 3-char match | 7 | Wrong regional panel. | med |
| company/analysis.py:855,1028-1033 | `_TAG_PATTERNS` | Keyword business tagging | 7 | Tag coverage gates model label. | med |
| company/analysis.py:858-918 | `BUSINESS_MODEL_RULES = (...)` | Ordered business-model rules | 6 | Interpretation should be AI+evidence. | med |
| redflags/industry.py:23-39 | `INDUSTRY_TAGS = frozenset({13})` | Fixed taxonomy | 3 | Coverage gaps → other. | med |
| redflags/industry.py:81-99 | `"lvmh","hermes","gucci" ...` | Luxury brand-name keywords | 7 | Unseen brands missed. | high |
| redflags/industry.py:108-121 | `_SIC_RANGES`; `_SIC_EXACT` | SIC maps | 4 | Standard codes. | low |
| redflags/industry.py:157-169 | `if "reit" in text ...` | Archetype substrings | 7 | Fragile tagging. | med |
| rules_accounting.py:570-589 | `min_ratio 0.85`, `max_accrual 0.10`, `3.5` ... | Universal accounting thresholds | 3 | One-size across models. | med |
| rules_accounting.py:578-582 | `{"reit":6.0,"utility":4.5,"airline":4.5}` | Leverage overrides (key mismatch) | 7 | Overrides likely disabled. | med |
| diagnostics.py:43-140 | Beneish/Altman/Piotroski coeffs | Published diagnostics | 2 | Validated; cite. | low |
| rules_business.py:18 | `STRUCTURAL_INDUSTRIES = frozenset({...})` | Fixed structural-decline set | 7 | Predetermined calls. | med |
| rules_industry.py:981-1250 | NRR/SBC/semi/REIT/luxury/energy/pharma thresholds | Industry rule thresholds | 3 | Configurable policy. | med |
| context_builder.py:991,1034 | `business = {}` | Business context always empty | 7 | Business/structural red flags permanently UNKNOWN. | high |

## 11. Reporting / Non-analyze

| Loc | Excerpt | Item | Cls | Impact | Sev |
|---|---|---|---|---|---|
| analysis/reporting.py:203 | `revenue {...} USD_m` | Peer revenue labeled USD_m | 7 | Mislabels converted peers. | low |
| valuation_report.py:112 | 9-ticker allowlist | Not reachable from analyze | 8 | — | med |
| portfolio/factors.py:714-756 | `_sector_default` | Not reachable from analyze | 8 | — | med |

---

## (a) Counts per classification

| Class | Count |
|---|---|
| 1 Mathematical invariant | 6 |
| 2 Validated financial methodology | 9 |
| 3 Configurable policy | 30 |
| 4 Provider-specific technical mapping | 6 |
| 5 Observable input requiring dynamic acquisition | 4 |
| 6 Economic interpretation requiring AI assistance | 2 |
| 7 Unjustified hardcoding requiring removal | 63 |
| 8 Test fixture / demonstration only | 8 |

## (b) Class-7 backlog

**High:** engine.py:716 (REIT 1.238) · engine.py:717 (VICI FFO=NI) · acquisition.py:107/140/155 (.US suffix, USD currency) · data.py:693 (price_currency→USD) · peers.py:78 (USD/CY2025 frames) · stock_valuation.py:110 (terminal g 3/2.5%) · stock_valuation.py:238-240 (unknown→US) · inputs.py:317-318 (tax 21% clamp) · inputs.py:309-310 (USD→US exposure) · forecast_ai.py:73/76-98 (5-company + MSFT evidence) · sectors.py:451-466 + conditions_case.py (filing proxies + fixture conditions) · research.py:71-78 (sectors[0]) · redflags/industry.py:81-99 (brand names) · context_builder.py:991 (business={}).

**Medium:** beta=1.0 fallbacks · peer tax 0.21 · `_sector_from_sic` · US-state/US default · data.py USD/EUR/TWD scaling + currency defaults · peers `.US` · FX table · 20-F currency + 0.17 tax · all `_fallback_assumptions` literals (4%/10%/21%/5%/2%/12%) · archetype substrings · `_is_financial` · 250bp + rf+120bp · `country_risk_reflected_in_cash_flows` · engine dispatch + high-growth trigger + REIT reconciliation/plug/NOI-proxy · library USD defaults · methods 21% + 5.5% ceiling · sectors US geography + USD→EUR + score clamp · research BUSINESS_KEYWORDS + region default · company keyword tagging · rules_accounting leverage keys · STRUCTURAL_INDUSTRIES.

**Low:** SBC 0% · zero dilution · reporting USD_m label.

## (c) Ambiguities resolved during implementation
- `country_risk_reflected_in_cash_flows` → 7 (per-company evidence), but implemented as a configurable+evidenced policy (§2).
- Synthetic coverage→spread table → 2 (Damodaran synthetic rating), keep with citation; only the 250bp missing branch is 7.
- Blume 0.67/0.33 → 2 (published estimator), configurable.
- GENERIC_SCENARIOS → 3 (labelled factor-direction), magnitudes move toward exposure-weighted later.
- `_classify_archetype`/substring dispatch → 7 (deterministic defect); the inference is 6 (AI-proposed + validated).
- SIC maps → redflags SIC = 4 (standard), `_sector_from_sic` catch-all = 7.
- `business = {}` → 7 (neutered rule family).
- MSFT/5-company evidence branches → 7 (reachable from production).
