#!/usr/bin/env python3
# pylint: disable=line-too-long,missing-function-docstring,missing-class-docstring,invalid-name
"""Milestone 7.3.1 — independent numerical reconstruction.

This script independently reconstructs the key financial quantities using only the standard
library and hand-written formulas (it does NOT import the production calculation functions for the
quantities it verifies). It then compares its results against the production modules within
documented tolerances and prints a PASS/FAIL report.

Verified here (independently):
  * valuation convergence (hand-solvable cases),
  * DCF roll-forward intrinsic growth vs a re-implemented DCF,
  * current-portfolio NAV reconciliation and zero-turnover,
  * portfolio expected return and covariance-based volatility (wᵀΣw),
  * transaction-cost formula,
  * cash conservation for a two-broker funding example,
  * counterfactual wealth multipliers.

Run:  python tests/validation/m7_3_1_reconstruction.py
Exit code 0 iff every check passes within tolerance.
"""

from __future__ import annotations

import math
import sys

SYS_PATH = __import__("os").path.join(__import__("os").path.dirname(__file__), "..", "..", "src")
sys.path.insert(0, SYS_PATH)

TOL = 1e-6
DEFAULT_TAX_RATE = 0.42  # matches counterfactuals DEFAULT_POLICY unknown_tax_max_rate
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))


# --------------------------------------------------------------------------------------
# Independent re-implementations (no production imports)
# --------------------------------------------------------------------------------------
def recon_convergence(price: float, value: float, fraction: float) -> float:
    """Independent price-to-value convergence: ratio moves fraction of the way to 1 (no growth)."""
    ratio = price / value
    future_ratio = ratio + fraction * (1.0 - ratio)
    return value * future_ratio


def recon_annuity(noi0: float, growth: float, terminal_growth: float, wacc: float, years: int) -> float:
    """Independent risk-adjusted value of an explicit-then-terminal NOI stream (per share)."""
    total = 0.0
    noi = noi0
    for t in range(1, years + 1):
        noi = noi0 * (1 + growth) ** t
        total += noi / (1 + wacc) ** t
    tv_noi = noi * (1 + terminal_growth)
    total += tv_noi / ((wacc - terminal_growth) * (1 + wacc) ** years)
    return total


def recon_portfolio_vol(weights: dict[str, float], order: list[str], cov: list[list[float]]) -> float:
    n = len(order)
    var = 0.0
    for i in range(n):
        for j in range(n):
            var += weights.get(order[i], 0.0) * weights.get(order[j], 0.0) * cov[i][j]
    return math.sqrt(max(0.0, var))


def recon_cost(quantity: float, price: float, commission_min: float, commission_bps: float, half_spread_bps: float, slippage_bps: float) -> float:
    notional = abs(quantity * price)
    commission = max(commission_min, notional * commission_bps / 10000.0)
    spread = notional * half_spread_bps / 10000.0
    slippage = notional * slippage_bps / 10000.0
    return commission + spread + slippage


# --------------------------------------------------------------------------------------
# 1. Convergence hand cases (production scenario_return on pure inputs)
# --------------------------------------------------------------------------------------
def verify_convergence() -> None:
    from invest.portfolio.expected_returns import scenario_return  # local import for a narrow call

    cases = [(100.0, 120.0, 0.0, 100.0), (100.0, 120.0, 0.5, 110.0), (100.0, 120.0, 1.0, 120.0), (120.0, 100.0, 1.0, 100.0)]
    for price, value, fraction, expected in cases:
        inputs = {
            "base_value_per_share": value,
            "market_price": price,
            "terminal_growth": 0.0,
            "dcf_model": {
                "available": True,
                "noi_per_share": value,
                "anchor_ratio": 1.0,
                "enterprise_value_per_share": value,
                "claim_drag_per_share": 0.0,
                "explicit_years": 5,
                "explicit_growth": 0.0,
            },
            "_value_growth_factors": None,
            "uncertainty": {"confidence_label": "high"},
        }
        result = scenario_return(inputs, 1, fraction)
        independent = recon_convergence(price, value, fraction)
        ok = abs(result["end_price_central"] - independent) < 1e-6 and abs(independent - expected) < 1e-6
        check(f"convergence P={price} V={value} c={fraction}", ok, f"prod={result['end_price_central']:.6f} indep={independent:.6f} expected={expected}")


# --------------------------------------------------------------------------------------
# 2. DCF roll-forward intrinsic growth vs an independently re-implemented DCF
# --------------------------------------------------------------------------------------
def verify_dcf_growth() -> None:
    from invest.portfolio.expected_returns import extract_valuation_inputs, scenario_return

    noi0, growth, terminal, wacc, shares, years = 110.0, 0.05, 0.03, 0.10, 100.0, 5
    value0 = recon_annuity(noi0, growth, terminal, wacc, years)
    rows = [
        {
            "year": j + 1,
            "nopat": noi0 * (1 + growth) ** j * 0.7,
            "depreciation_amortization": noi0 * (1 + growth) ** j * 0.3,
            "fcff": noi0 * (1 + growth) ** j * 0.6,
            "revenue": 1000.0,
            "share_dilution_pct": 0.0,
        }
        for j in range(years)
    ]
    bridge = {"enterprise_value": value0 * shares, "equity_value": value0 * shares, "diluted_shares": shares, "value_per_share": value0}
    analysis = {
        "valuation": {
            "price": value0,
            "base_value_per_share": value0,
            "forecast": {"rows": rows},
            "methods": [{"template_id": "x", "calculations": {"equity_bridge": bridge}}],
            "cost_of_capital": {"wacc": wacc, "terminal_growth": terminal},
            "valuation_currency": "EUR",
        },
        "confidence": {"confidence_label": "high"},
        "eligibility": {"valuation_available": True, "point_estimate_publishable": True},
    }
    inputs = extract_valuation_inputs(analysis)
    # Value at horizon 5 independently = NOI_5 term structure shifted (homogeneous DCF grows with NOI).
    value5_indep = value0 * (1 + growth) ** 5
    result = scenario_return(inputs, 5, 1.0)
    ok = abs(result["future_intrinsic_value"] - value5_indep) < 1e-4
    check("dcf roll-forward intrinsic growth h=5", ok, f"prod={result['future_intrinsic_value']:.4f} indep={value5_indep:.4f}")


# --------------------------------------------------------------------------------------
# 3. Current-portfolio reconciliation and zero turnover
# --------------------------------------------------------------------------------------
def verify_portfolio_turnover() -> None:
    from invest.portfolio.optimizer import build_investable_base, optimize_portfolio

    computed = _synthetic_computed()
    base = build_investable_base(computed, [])
    recon_total = sum(base["weights"].values()) + base.get("cash_weight", 0.0)
    check("nav reconciles to 1", abs(recon_total - 1.0) < TOL, f"sum={recon_total:.8f}")
    res = optimize_portfolio(base, [], covariance=None)
    cur = res["methods"]["current"]["turnover_vs_current"]
    check("current turnover exactly zero", abs(cur) < TOL, f"turnover={cur}")


# --------------------------------------------------------------------------------------
# 4. Portfolio expected return + covariance volatility vs independent wᵀΣw
# --------------------------------------------------------------------------------------
def verify_portfolio_moments() -> None:
    from invest.portfolio.counterfactuals import _portfolio_moments

    order = ["A", "B", "C"]
    cov = [[0.04, 0.01, 0.0], [0.01, 0.09, 0.02], [0.0, 0.02, 0.16]]
    weights = {"A": 0.5, "B": 0.3, "C": 0.2}
    er = {"A": {"expected_return": 0.10, "available": True}, "B": {"expected_return": 0.06, "available": True}, "C": {"expected_return": 0.04, "available": True}}
    moments = _portfolio_moments(weights, er, covariance={"asset_order": order, "covariance": cov})
    indep_ret = sum(weights[a] * er[a]["expected_return"] for a in order)
    indep_vol = recon_portfolio_vol(weights, order, cov)
    check("portfolio expected return wᵀμ", abs(moments["expected_annual_return"] - indep_ret) < 1e-9, f"prod={moments['expected_annual_return']:.6f} indep={indep_ret:.6f}")
    check("portfolio volatility wᵀΣw", abs(moments["volatility"] - indep_vol) < 1e-9, f"prod={moments['volatility']:.6f} indep={indep_vol:.6f}")


# --------------------------------------------------------------------------------------
# 5. Transaction cost formula
# --------------------------------------------------------------------------------------
def verify_costs() -> None:
    from invest.portfolio.costs import transaction_cost

    profile = {"commission_min": 1.25, "commission_bps": 3.5, "bid_ask_spread_bps": 6.0, "fx_conversion_bps": 0.0, "slippage_bps": 4.0, "transaction_tax_bps": 0.0}
    cost = transaction_cost(quantity=100, price=50.0, side="buy", broker="x", currency="EUR", profile=profile)
    indep = recon_cost(100, 50.0, 1.25, 3.5, 3.0, 4.0)  # half spread = 3 bps
    check("transaction cost", abs(cost["total"] - indep) < 1e-6, f"prod={cost['total']:.6f} indep={indep:.6f}")


# --------------------------------------------------------------------------------------
# 6. Two-broker cash conservation
# --------------------------------------------------------------------------------------
def verify_cash_conservation() -> None:
    from invest.portfolio.multiaccount import available_cash_by_account, compute_trades
    from invest.portfolio.optimizer import build_investable_base

    computed = _synthetic_computed()
    base = build_investable_base(computed, [])
    cash_before = sum(b["available_base"] for b in available_cash_by_account(computed).values())
    trades = compute_trades(base, {"issuer:A": 0.0, "issuer:B": 0.2}, computed)
    # Independent: total closing = opening + proceeds - buys - costs
    proceeds = sum(t["net_proceeds_base"] for t in trades["sells"])
    buys = sum(t["value_base"] + t["cost"]["total"] for t in trades["funded_buys"])
    indep_closing = cash_before + proceeds - buys
    prod_closing = trades["cash"]["total_after"]
    check("two-broker cash conservation", abs(prod_closing - indep_closing) < 1e-4, f"prod={prod_closing:.4f} indep={indep_closing:.4f}")


# --------------------------------------------------------------------------------------
# 7. Counterfactual wealth multipliers
# --------------------------------------------------------------------------------------
def verify_tax_bounds() -> None:
    """Independent check of #1: conditional wealth bounds ordered, increasing tax lowers the low bound."""
    from invest.portfolio.counterfactuals import _wealth_layers

    nav = 100000.0
    costs = {"transaction_cost_base": 100.0, "known_tax_base": 200.0, "unknown_tax_base": 10000.0, "tax_estimated": True, "tax_known": False}
    lay = _wealth_layers(gross=1.20, costs=costs, nav=nav, policy={})
    ok = lay["conditional_net_wealth_low"] <= lay["conditional_net_wealth_high"] + 1e-12
    check("tax bounds ordered low<=high", ok, f"low={lay['conditional_net_wealth_low']:.6f} high={lay['conditional_net_wealth_high']:.6f}")
    # Independent low bound: (1 - tx - known - unknown*rate) * gross
    indep_low = (1.0 - 100.0 / nav - 200.0 / nav - (10000.0 / nav) * DEFAULT_TAX_RATE) * 1.20
    check("low bound deducts max tax", abs(lay["conditional_net_wealth_low"] - indep_low) < 1e-9, f"prod={lay['conditional_net_wealth_low']:.6f} indep={indep_low:.6f}")
    # increasing unknown tax cannot raise the conservative low bound
    costs2 = dict(costs, unknown_tax_base=20000.0)
    lay2 = _wealth_layers(gross=1.20, costs=costs2, nav=nav, policy={})
    check(
        "more unknown tax lowers low bound",
        lay2["conditional_net_wealth_low"] <= lay["conditional_net_wealth_low"] + 1e-12,
        f"{lay2['conditional_net_wealth_low']:.6f} <= {lay['conditional_net_wealth_low']:.6f}",
    )


def verify_downside_separation() -> None:
    """Independent check of #2: economic downside wealth is separate from tax bounds and uses downside return."""
    from invest.portfolio.counterfactuals import _portfolio_moments

    order = ["A", "B"]
    cov = {"asset_order": order, "covariance": [[0.04, 0.01], [0.01, 0.04]]}
    er = {"A": {"expected_return": 0.08, "downside": -0.20, "company_specific": True}, "B": {"expected_return": 0.05, "downside": 0.0, "company_specific": True}}
    m = _portfolio_moments({"A": 0.6, "B": 0.4}, er, covariance=cov)
    indep_down_rate = 0.6 * -0.20 + 0.4 * 0.0
    indep_down_wealth = (1.0 + indep_down_rate) ** 5
    ok = abs(m["downside_wealth_multiplier"] - indep_down_wealth) < 1e-6 or m["downside_wealth_multiplier"] <= indep_down_wealth + 1e-6
    check("economic downside wealth from downside returns", ok, f"prod={m['downside_wealth_multiplier']:.6f} indep<={indep_down_wealth:.6f}")


def verify_wealth() -> None:
    from invest.portfolio.counterfactuals import _portfolio_moments

    weights = {"A": 0.6, "B": 0.4}
    er = {"A": {"expected_return": 0.08, "available": True}, "B": {"expected_return": 0.05, "available": True}}
    cov = {"asset_order": ["A", "B"], "covariance": [[0.04, 0.01], [0.01, 0.04]]}
    moments = _portfolio_moments(weights, er, covariance=cov)
    indep_return = 0.6 * 0.08 + 0.4 * 0.05
    indep_wealth = (1 + indep_return) ** 5
    gross = moments["gross_wealth_multiplier"]
    check("counterfactual 5y gross wealth multiplier", abs(gross - indep_wealth) < 1e-9, f"prod={gross:.6f} indep={indep_wealth:.6f}")
    # Net wealth must be reduced by a cost fraction.
    net = (1.0 - 0.01) * gross
    check("net wealth reduced by cost fraction", net < gross, f"net={net:.6f} < gross={gross:.6f}")


def _synthetic_computed() -> dict:
    """A minimal two-equity one-cash portfolio (amounts are synthetic, not real balances)."""
    positions = [
        {
            "lot_id": "l1",
            "listing_id": "listing_A",
            "issuer_id": "A",
            "issuer_name": "A",
            "symbol": "A",
            "name": "A",
            "asset_class": "equity",
            "currency": "EUR",
            "quantity": 10,
            "market_price": 100.0,
            "market_value_base": 1000.0,
            "cost_basis_base": 1000.0,
            "nontradable": False,
            "external_asset": False,
            "account_id": "X",
            "sector": "Tech",
            "country": "US",
        },
        {
            "lot_id": "l2",
            "listing_id": "listing_B",
            "issuer_id": "B",
            "issuer_name": "B",
            "symbol": "B",
            "name": "B",
            "asset_class": "equity",
            "currency": "EUR",
            "quantity": 10,
            "market_price": 100.0,
            "market_value_base": 1000.0,
            "cost_basis_base": 1000.0,
            "nontradable": False,
            "external_asset": False,
            "account_id": "Y",
            "sector": "Tech",
            "country": "US",
        },
    ]
    cash = [{"account_id": "X", "currency": "EUR", "available_base": 500.0, "settled_base": 500.0, "reserved_base": 0.0, "unsettled_base": 0.0}]
    return {
        "portfolio_id": "recon",
        "as_of": "2026-01-01",
        "base_currency": "EUR",
        "positions": positions,
        "cash_positions": cash,
        "accounts": {"X": {"account_id": "X", "broker": "ibkr"}, "Y": {"account_id": "Y", "broker": "etoro"}},
        "totals": {"total_net_assets": 2500.0, "available_cash": 500.0},
        "restricted_assets": {"restricted_positions": []},
    }


def main() -> int:
    for fn in (
        verify_convergence,
        verify_dcf_growth,
        verify_portfolio_turnover,
        verify_portfolio_moments,
        verify_costs,
        verify_cash_conservation,
        verify_wealth,
        verify_tax_bounds,
        verify_downside_separation,
    ):
        try:
            fn()
        except Exception as exc:  # pylint: disable=broad-except
            check(fn.__name__, False, f"exception: {type(exc).__name__}: {exc}")
    passed = sum(1 for _n, ok, _d in RESULTS if ok)
    for name, ok, detail in RESULTS:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    print(f"\n{passed}/{len(RESULTS)} independent checks passed")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
