"""Independent numerical reconstruction for M7.1.1 validation.

This script deliberately does not import the production risk/performance calculation modules.
It reads raw portfolio, market-data and analysis JSON files, reconstructs representative values
with separate standard-library implementations, and compares them to a saved production report.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path


def parse_date(text):
    return date.fromisoformat(str(text)[:10])


def monthly_last_dates(market, start, end):
    rows = market["benchmark"]["series"]
    by_month = {}
    for row in rows:
        d = parse_date(row["date"])
        if start <= d <= end:
            by_month[(d.year, d.month)] = d
    return [by_month[k] for k in sorted(by_month)]


def price_on_or_before(rows, d):
    best = None
    for row in rows:
        rd = parse_date(row["date"])
        if rd <= d:
            best = row
    return float(best["close"]) if best else None


def fx_on_or_before(market, currency, base, d):
    currency = str(currency or base).upper()
    if currency == base:
        return 1.0
    rows = (market.get("fx") or {}).get(currency) or []
    best = None
    for row in rows:
        rd = parse_date(row["date"])
        if rd <= d:
            best = row
    return float(best["rate"]) if best else None


def latest_snapshot(portfolio, d):
    snapshots = [s for s in portfolio.get("snapshots") or [] if parse_date(s.get("statement_date")) <= d]
    if not snapshots:
        return None
    return max(snapshots, key=lambda s: (s.get("statement_date") or "", s.get("imported_at") or ""))


def state_at(portfolio, d):
    snapshot = latest_snapshot(portfolio, d)
    if snapshot:
        return snapshot.get("lots") or [], snapshot.get("cash_positions") or []
    return portfolio.get("lots") or [], portfolio.get("cash_positions") or []


def nav_at(portfolio, market, d, base="EUR"):
    lots, cash_rows = state_at(portfolio, d)
    total = 0.0
    for lot in lots:
        listing_id = lot.get("listing_id")
        rows = (market.get("prices") or {}).get(listing_id) or []
        price = price_on_or_before(rows, d)
        if price is None:
            price = lot.get("market_price")
        fx = fx_on_or_before(market, lot.get("currency"), base, d)
        if price is not None and fx is not None:
            total += float(lot.get("quantity") or 0.0) * float(price) * fx
    for cash in cash_rows:
        fx = fx_on_or_before(market, cash.get("currency"), base, d)
        if fx is not None:
            total += (float(cash.get("settled_amount") or 0.0) + float(cash.get("unsettled_amount") or 0.0)) * fx
    return total


def holdings_at(portfolio, market, d, base="EUR"):
    lots, cash_rows = state_at(portfolio, d)
    values = {}
    for lot in lots:
        listing_id = lot.get("listing_id")
        rows = (market.get("prices") or {}).get(listing_id) or []
        price = price_on_or_before(rows, d)
        if price is None:
            price = lot.get("market_price")
        fx = fx_on_or_before(market, lot.get("currency"), base, d)
        if price is not None and fx is not None:
            values[str(listing_id)] = values.get(str(listing_id), 0.0) + float(lot.get("quantity") or 0.0) * float(price) * fx
    for cash in cash_rows:
        fx = fx_on_or_before(market, cash.get("currency"), base, d)
        if fx is not None:
            key = f"CASH_{str(cash.get('currency') or base).upper()}"
            values[key] = values.get(key, 0.0) + (float(cash.get("settled_amount") or 0.0) + float(cash.get("unsettled_amount") or 0.0)) * fx
    nav = sum(values.values())
    return {key: value / nav for key, value in values.items() if nav > 0}, nav


def independent_xirr(cashflows):
    flows = sorted(cashflows)
    start = flows[0][0]

    def npv(rate):
        return sum(amount / ((1.0 + rate) ** ((d - start).days / 365.0)) for d, amount in flows)

    lo, hi = -0.9999, 10.0
    f_lo = npv(lo)
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-10:
            return mid
        if f_lo * f_mid <= 0:
            hi = mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2


def money_weighted_xirr(period_dates, navs, transactions):
    flows = [(period_dates[0], -navs[0])]
    for tx in transactions:
        tx_type = str(tx.get("type") or "").lower()
        d = parse_date(tx.get("trade_date") or tx.get("date"))
        if not (period_dates[0] < d <= period_dates[-1]):
            continue
        amount = abs(float(tx.get("amount") or 0.0))
        if tx_type in {"deposit", "contribution"}:
            flows.append((d, -amount))
        elif tx_type in {"withdrawal", "distribution_out"}:
            flows.append((d, amount))
    flows.append((period_dates[-1], navs[-1]))
    return independent_xirr(flows), flows


def independent_twr(period_dates, navs, transactions):
    flows = []
    for tx in transactions:
        tx_type = str(tx.get("type") or "").lower()
        d = parse_date(tx.get("trade_date") or tx.get("date"))
        amount = abs(float(tx.get("amount") or 0.0))
        if tx_type in {"deposit", "contribution"}:
            flows.append((d, amount))
        elif tx_type in {"withdrawal", "distribution_out"}:
            flows.append((d, -amount))
    twr = 1.0
    returns = []
    for idx in range(1, len(period_dates)):
        start, end = period_dates[idx - 1], period_dates[idx]
        in_flows = [(d, amount) for d, amount in flows if start < d <= end]
        net = sum(amount for _, amount in in_flows)
        days = (end - start).days
        weighted = sum(amount * max(0.0, min(1.0, (end - d).days / days)) for d, amount in in_flows) if days > 0 else 0.0
        r = (navs[idx] - navs[idx - 1] - net) / (navs[idx - 1] + weighted)
        returns.append(r)
        twr *= 1 + r
    return twr - 1, returns


def independent_risk(returns):
    n = len(returns)
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / (n - 1)
    vol = math.sqrt(var) * math.sqrt(12)
    wealth = [1.0]
    for r in returns:
        wealth.append(wealth[-1] * (1 + r))
    peak = wealth[0]
    max_dd = 0.0
    for value in wealth:
        peak = max(peak, value)
        max_dd = min(max_dd, value / peak - 1)
    sorted_returns = sorted(returns)
    quantile = sorted_returns[min(n - 1, max(0, math.floor(0.05 * (n - 1))))]
    var_hist = max(0.0, -quantile)
    tail = [r for r in sorted_returns if r <= quantile]
    cvar = max(0.0, -sum(tail) / len(tail))
    return {"annualized_volatility": vol, "max_drawdown": max_dd, "historical_var": var_hist, "historical_cvar": cvar, "tail_count": len(tail), "n_obs": n}


def independent_fx_attribution(period_dates, navs, transactions, portfolio, market):
    base = "EUR"
    # Build raw local price and FX return helpers per asset listing.
    local_series = {}
    fx_series = {}
    lots, cash_rows = state_at(portfolio, period_dates[0])
    keys = set()
    for lot in lots:
        keys.add(str(lot.get("listing_id")))
    for cash in cash_rows:
        keys.add(f"CASH_{str(cash.get('currency') or base).upper()}")
    for key in keys:
        if key.startswith("CASH_"):
            ccy = key.split("_", 1)[1]
            local_series[key] = [(d, 1.0) for d in period_dates]
            fx_series[key] = [(d, fx_on_or_before(market, ccy, base, d)) for d in period_dates]
        else:
            rows = (market.get("prices") or {}).get(key) or []
            local_series[key] = [(d, price_on_or_before(rows, d)) for d in period_dates]
            lot = next((x for x in lots if str(x.get("listing_id")) == key), {})
            fx_series[key] = [(d, fx_on_or_before(market, lot.get("currency"), base, d)) for d in period_dates]
    components = {"local_asset_performance": 0.0, "currency_translation": 0.0, "asset_fx_interaction": 0.0, "fees_financing_taxes": 0.0, "residual_unexplained": 0.0}
    for idx in range(1, len(period_dates)):
        start_d = period_dates[idx - 1]
        weights, _ = holdings_at(portfolio, market, start_d)
        local_comp = fx_comp = inter_comp = 0.0
        covered = 0.0
        for key, weight in weights.items():
            l_prev, l_curr = local_series[key][idx - 1][1], local_series[key][idx][1]
            f_prev, f_curr = fx_series[key][idx - 1][1], fx_series[key][idx][1]
            if None in (l_prev, l_curr, f_prev, f_curr, l_prev == 0, f_prev == 0):
                continue
            lr = l_curr / l_prev - 1
            fr = f_curr / f_prev - 1
            local_comp += weight * lr
            fx_comp += weight * fr
            inter_comp += weight * lr * fr
            covered += weight
        start_d_nav = navs[idx - 1]
        costs = 0.0
        for tx in portfolio.get("transactions") or []:
            tx_date = parse_date(tx.get("trade_date") or tx.get("date"))
            if not (period_dates[idx - 1] < tx_date <= period_dates[idx]):
                continue
            if str(tx.get("type") or "").lower() in {"fee", "commission", "financing", "tax", "withholding_tax"}:
                fx = fx_on_or_before(market, tx.get("currency"), base, tx_date) or 1.0
                costs += abs(float(tx.get("amount") or 0.0)) * fx
        costs_component = -(costs / start_d_nav) if start_d_nav else 0.0
        # Expected portfolio period return recomputed independently (Modified Dietz), matching component residual identity.
        _twr_total, returns = independent_twr(period_dates[: idx + 1], navs[: idx + 1], transactions)
        period_return = returns[-1]
        residual = period_return - (local_comp + fx_comp + inter_comp + costs_component)
        components["local_asset_performance"] += local_comp
        components["currency_translation"] += fx_comp
        components["asset_fx_interaction"] += inter_comp
        components["fees_financing_taxes"] += costs_component
        components["residual_unexplained"] += residual
    return components


def independent_covariance(portfolio, market, as_of, base="EUR"):
    lots, cash_rows = state_at(portfolio, as_of)
    # Current weights (independent values).
    current_values = {}
    market.get("instrument_metadata") or {}
    lots_meta = {}
    for lot in lots:
        key = str(lot.get("listing_id"))
        rows = (market.get("prices") or {}).get(key) or []
        price = price_on_or_before(rows, as_of)
        fx = fx_on_or_before(market, lot.get("currency"), base, as_of)
        if price is None or fx is None:
            continue
        current_values[key] = current_values.get(key, 0.0) + float(lot.get("quantity") or 0.0) * float(price) * fx
        lots_meta[key] = {"currency": lot.get("currency"), "prices": rows, "is_cash": False}
    for cash in cash_rows:
        ccy = str(cash.get("currency") or base).upper()
        key = f"CASH_{ccy}"
        fx = fx_on_or_before(market, ccy, base, as_of)
        if fx is None:
            continue
        current_values[key] = current_values.get(key, 0.0) + (float(cash.get("settled_amount") or 0.0) + float(cash.get("unsettled_amount") or 0.0)) * fx
        lots_meta[key] = {"currency": ccy, "prices": [], "is_cash": True}
    nav = sum(current_values.values())
    weights_raw = {key: value / nav for key, value in current_values.items() if value > 0}
    asset_ids = sorted(weights_raw)
    dates = monthly_last_dates(market, date(1999, 1, 1), as_of)
    # Base price series for each asset.
    base_prices = {}
    for asset_id in asset_ids:
        info = lots_meta[asset_id]
        series = []
        for d in dates:
            local = 1.0 if info["is_cash"] else price_on_or_before(info["prices"], d)
            rate = fx_on_or_before(market, info["currency"], base, d)
            series.append(local * rate if local is not None and rate is not None else None)
        base_prices[asset_id] = series
    raw_returns = {}
    for asset_id in asset_ids:
        series = base_prices[asset_id]
        raw_returns[asset_id] = [series[i] / series[i - 1] - 1 if series[i] is not None and series[i - 1] else None for i in range(1, len(series))]
    length = len(dates) - 1
    valid_indices = [idx for idx in range(length) if all(raw_returns[a][idx] is not None for a in asset_ids)]
    n_obs = len(valid_indices)
    returns = {a: [raw_returns[a][idx] for idx in valid_indices] for a in asset_ids}
    means = {a: sum(returns[a]) / n_obs for a in asset_ids}
    sample_cov = [[sum((returns[a][k] - means[a]) * (returns[b][k] - means[b]) for k in range(n_obs)) / (n_obs - 1) for b in asset_ids] for a in asset_ids]
    weights = [weights_raw[a] for a in asset_ids]
    intensity = min(0.9, max(0.0, len(asset_ids) / float(n_obs)))
    corrs = []
    for i in range(len(asset_ids)):
        for j in range(i + 1, len(asset_ids)):
            denom = math.sqrt(sample_cov[i][i] * sample_cov[j][j])
            if denom > 0:
                corrs.append(sample_cov[i][j] / denom)
    avg_corr = sum(corrs) / len(corrs) if corrs else 0.0
    target_corr = max(-1.0 / max(1, len(asset_ids) - 1), min(1.0, avg_corr))
    cov = [[0.0] * len(asset_ids) for _ in asset_ids]
    for i in range(len(asset_ids)):
        for j in range(len(asset_ids)):
            if i == j:
                cov[i][j] = sample_cov[i][i]
            else:
                target = target_corr * math.sqrt(max(0.0, sample_cov[i][i]) * max(0.0, sample_cov[j][j]))
                cov[i][j] = (1 - intensity) * sample_cov[i][j] + intensity * target
    port_var = sum(weights[i] * weights[j] * cov[i][j] for i in range(len(asset_ids)) for j in range(len(asset_ids)))
    port_vol = math.sqrt(max(0.0, port_var))
    components = []
    for i in range(len(asset_ids)):
        sigma_iw = sum(cov[i][j] * weights[j] for j in range(len(asset_ids)))
        components.append(weights[i] * (sigma_iw / port_vol) if port_vol > 0 else 0.0)
    pct = [c / port_vol if port_vol > 0 else 0.0 for c in components]
    return {
        "asset_ids": asset_ids,
        "n_obs": n_obs,
        "periods_per_year": 12,
        "portfolio_volatility_annualized": port_vol * math.sqrt(12),
        "component_risk_pct": pct,
        "component_reconciliation_sum": sum(pct),
        "shrinkage_intensity": intensity,
    }


def independent_stress(portfolio, market, analysis_payload, as_of):
    lots, cash_rows = state_at(portfolio, as_of)
    base = "EUR"
    values = {}
    for lot in lots:
        key = str(lot.get("listing_id"))
        rows = (market.get("prices") or {}).get(key) or []
        price = price_on_or_before(rows, as_of)
        fx = fx_on_or_before(market, lot.get("currency"), base, as_of)
        if price is None or fx is None:
            continue
        values[key] = {
            "value": float(lot.get("quantity") or 0.0) * float(price) * fx,
            "asset_class": (portfolio.get("instruments") or {}).get(lot.get("instrument_id"), {}).get("asset_class") or lot.get("asset_class"),
            "currency": lot.get("currency"),
            "symbol": lot.get("symbol"),
            "meta": ((market.get("instrument_metadata") or {}).get(key) or {}),
            "rows": rows,
        }
    cash_total = 0.0
    for cash in cash_rows:
        fx = fx_on_or_before(market, cash.get("currency"), base, as_of)
        cash_total += (float(cash.get("settled_amount") or 0.0) + float(cash.get("unsettled_amount") or 0.0)) * (fx or 0.0)
    equity_loss = 0.0
    for info in values.values():
        if str(info["asset_class"]).lower() in {"equity", "etf", "fund", "reit", "stock", "default"}:
            beta = float(info["meta"].get("equity_beta", 1.0))
            equity_loss += info["value"] * 0.20 * beta
    # Independent historical COVID scenario: use the same point-in-time start and end observations.
    covid_loss = 0.0
    start = parse_date(market["stress_periods"]["covid_2020"]["start"])
    end = parse_date(market["stress_periods"]["covid_2020"]["end"])
    for info in values.values():
        rows = info["rows"]
        start_price = price_on_or_before(rows, start)
        end_price = price_on_or_before(rows, end)
        if start_price is None or end_price is None:
            continue
        local_ret = end_price / start_price - 1
        fx_start = fx_on_or_before(market, info["currency"], base, start)
        fx_end = fx_on_or_before(market, info["currency"], base, end)
        if fx_start is None or fx_end is None:
            continue
        base_ret = (1 + local_ret) * (fx_end / fx_start) - 1
        covid_loss += -info["value"] * base_ret
    for cash in cash_rows:
        currency = str(cash.get("currency") or base).upper()
        amount = (float(cash.get("settled_amount") or 0.0) + float(cash.get("unsettled_amount") or 0.0)) * (fx_on_or_before(market, currency, base, as_of) or 0.0)
        if currency == base:
            continue
        fx_start = fx_on_or_before(market, currency, base, start)
        fx_end = fx_on_or_before(market, currency, base, end)
        if fx_start and fx_end:
            covid_loss += -amount * (fx_end / fx_start - 1)
    # Independent oil B scenario: XOM/DAL analysis isolated Brent sensitivities, direct positions only.
    oil_loss = 0.0
    results = analysis_payload.get("results") or []
    by_ticker = {str(row.get("ticker") or "").upper(): row for row in results}
    for info in values.values():
        ticker = str(info.get("symbol") or "").upper()
        analysis_row = by_ticker.get(ticker)
        if not analysis_row:
            continue
        for factor_id, impact in (analysis_row.get("isolated_factor_valuations") or {}).items():
            if "brent" not in factor_id.lower() and "oil" not in factor_id.lower():
                continue
            iv = impact.get("intrinsic_value_per_share") or {}
            pct_change = iv.get("pct_change")
            factor_shocks = impact.get("factor_shocks") or []
            shock_pct = None
            if factor_shocks:
                shock = factor_shocks[0]
                path_deltas = shock.get("path_deltas") or {}
                delta = next(iter(path_deltas.values())) if path_deltas else None
                base_value = None
                for scenario in ((analysis_row.get("dependencies") or {}).get("scenario_results") or {}).values():
                    for path in scenario.get("factor_paths") or []:
                        if path.get("factor_id") == factor_id and path.get("baseline") not in (None, 0):
                            base_value = path.get("baseline")
                            break
                    if base_value:
                        break
                if base_value and delta is not None:
                    shock_pct = float(delta) / float(base_value) * 100.0
            if pct_change is not None and shock_pct:
                sensitivity_per_pct = float(pct_change) / float(shock_pct)
                intrinsic_change = 0.25 * sensitivity_per_pct
                oil_loss += -info["value"] * intrinsic_change
    return {"nav": sum(info["value"] for info in values.values()) + cash_total, "equity_decline_20_loss": equity_loss, "covid_crash_2020_loss": covid_loss, "oil_increase_25_B_loss": oil_loss}


def compare(name, independent, production, tolerance, unit="value"):
    diff = independent - production
    passed = abs(diff) <= tolerance
    return {"metric": name, "independent": independent, "production": production, "difference": diff, "tolerance": tolerance, "unit": unit, "passed": passed}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--portfolio", required=True)
    parser.add_argument("--market-data", required=True)
    parser.add_argument("--analysis-results", required=True)
    parser.add_argument("--production-report", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    portfolio = json.loads(Path(args.portfolio).read_text(encoding="utf-8"))
    market = json.loads(Path(args.market_data).read_text(encoding="utf-8"))
    analysis_payload = json.loads(Path(args.analysis_results).read_text(encoding="utf-8"))
    production = json.loads(Path(args.production_report).read_text(encoding="utf-8"))
    as_of = parse_date(production["as_of"])
    # Monthly NAV series matching production's valid snapshot-period start.
    snapshot_dates = sorted({parse_date(s["statement_date"]) for s in portfolio.get("snapshots") or [] if s.get("statement_date")})
    benchmark_dates = [parse_date(row["date"]) for row in market["benchmark"]["series"] if parse_date(row["date"]) <= as_of]
    start_default = max(snapshot_dates[0], benchmark_dates[0])
    period_dates = monthly_last_dates(market, start_default, as_of)
    window = int(production.get("performance", {}).get("coverage", {}).get("observations") or len(period_dates)) + 1
    if len(period_dates) > window:
        period_dates = period_dates[-window:]
    navs = [nav_at(portfolio, market, d) for d in period_dates]
    twr, returns = independent_twr(period_dates, navs, portfolio.get("transactions") or [])
    xirr, xirr_flows = money_weighted_xirr(period_dates, navs, portfolio.get("transactions") or [])
    risk = independent_risk(returns)
    fx_attr = independent_fx_attribution(period_dates, navs, portfolio.get("transactions") or [], portfolio, market)
    cov = independent_covariance(portfolio, market, as_of)
    stress = independent_stress(portfolio, market, analysis_payload, as_of)
    perf = production["performance"]
    prod_cov = production["correlations"]["stabilized_covariance"]
    prod_stress = production["stress"]["scenarios"]
    rows = [
        compare("nav_as_of", nav_at(portfolio, market, as_of), production["overview"]["totals"]["total_net_assets"], 1e-4),
        compare("time_weighted_return", twr, perf["time_weighted_return"], 1e-8),
        compare("money_weighted_return_xirr", xirr, perf["money_weighted_return_xirr"], 1e-8),
        compare(
            "realized_gains_base",
            sum(
                (
                    float(tx.get("realized_pnl") or 0.0) * (fx_on_or_before(market, tx.get("currency"), "EUR", parse_date(tx.get("trade_date"))) or 1.0)
                    for tx in portfolio.get("transactions") or []
                    if str(tx.get("type") or "").lower() == "sell" and period_dates[0] < parse_date(tx.get("trade_date")) <= period_dates[-1]
                ),
                0.0,
            ),
            perf["realized_gains_base"],
            1e-6,
        ),
        compare("fx_currency_translation", fx_attr["currency_translation"], perf["currency_attribution"]["component_sums_arithmetic"]["currency_translation"], 1e-6),
        compare("fx_asset_fx_interaction", fx_attr["asset_fx_interaction"], perf["currency_attribution"]["component_sums_arithmetic"]["asset_fx_interaction"], 1e-6),
        compare("fx_local_asset_performance", fx_attr["local_asset_performance"], perf["currency_attribution"]["component_sums_arithmetic"]["local_asset_performance"], 2e-4),
        compare("annualized_volatility", risk["annualized_volatility"], perf["risk"]["metrics"]["annualized_volatility"], 1e-8),
        compare("max_drawdown", risk["max_drawdown"], perf["risk"]["metrics"]["max_drawdown"], 1e-8),
        compare("historical_var_95", risk["historical_var"], perf["risk"]["metrics"]["historical_var"], 1e-8),
        compare("historical_cvar_95", risk["historical_cvar"], perf["risk"]["metrics"]["historical_cvar"], 1e-8),
        compare("portfolio_volatility_annualized", cov["portfolio_volatility_annualized"], prod_cov["portfolio_volatility_annualized"], 2e-4),
        compare("covariance_observations", float(cov["n_obs"]), float(production["correlations"]["n_obs"]), 0.0),
        compare("risk_contribution_reconciliation_sum", cov["component_reconciliation_sum"], prod_cov["component_reconciliation_sum"], 1e-8),
        compare("equity_decline_20_A_loss", stress["equity_decline_20_loss"], prod_stress["equity_decline_20"]["loss_base"], 2e-3),
        compare("covid_crash_2020_historical_loss", stress["covid_crash_2020_loss"], prod_stress["covid_crash_2020"]["loss_base"], 2e-3),
        compare("oil_increase_25_B_market_loss", stress["oil_increase_25_B_loss"], prod_stress["oil_increase_25"]["loss_base"], 2e-3),
    ]
    # Compare production component risk contribution percent vector independently (same asset order where available).
    prod_ids = production["correlations"]["asset_ids"]
    prod_pct = prod_cov["component_risk_pct"]
    cov_by_id = dict(zip(cov["asset_ids"], cov["component_risk_pct"], strict=True))
    for idx, asset_id in enumerate(prod_ids):
        if asset_id in cov_by_id:
            rows.append(compare(f"component_risk_pct:{asset_id}", cov_by_id[asset_id], prod_pct[idx], 5e-5, "fraction_of_portfolio_vol"))
    output = {
        "validation_script": "tests/validation/m7_1_1_independent_reconstruction.py",
        "production_report": args.production_report,
        "portfolio": args.portfolio,
        "market_data": args.market_data,
        "independent_method": "Standard-library reconstruction from raw portfolio/market/analysis JSON; does not import production calculation modules.",
        "period_start": period_dates[0].isoformat(),
        "period_end": period_dates[-1].isoformat(),
        "independent_inputs": {
            "navs": navs,
            "period_returns": returns,
            "xirr_cashflows": [{"date": d.isoformat(), "amount": a} for d, a in xirr_flows],
            "risk": risk,
            "fx_components": fx_attr,
            "covariance_asset_ids": cov["asset_ids"],
            "covariance_n_obs": cov["n_obs"],
            "stress": stress,
        },
        "comparisons": rows,
        "all_passed": all(row["passed"] for row in rows),
        "failures": [row for row in rows if not row["passed"]],
    }
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"all_passed": output["all_passed"], "comparisons": len(rows), "failures": output["failures"]}, indent=2))


if __name__ == "__main__":
    main()
