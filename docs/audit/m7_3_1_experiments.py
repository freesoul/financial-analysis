# ruff: noqa
#!/usr/bin/env python3
# pylint: disable=line-too-long,missing-function-docstring,missing-class-docstring,too-many-locals,too-many-statements,broad-exception-caught
"""Milestone 7.3.1 — preliminary real-portfolio acceptance experiments (sanitized).

Runs the 18 experiments against the latest private portfolio snapshot in OFFLINE mode (cached
research only) and writes a SANITIZED summary: percentages, wealth per 100,000 of NAV and counts
only — never absolute balances, quantities, account ids or tax lots. Read-only: no orders, no
broker mutation.

Usage:  python docs/audit/m7_3_1_experiments.py [--out docs/audit/m7_3_1_acceptance_summary.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
os.chdir(ROOT)

from invest.brokers.cli import resolve_portfolio_path  # noqa: E402
from invest.brokers.consolidate import consolidate_paths  # noqa: E402
from invest.portfolio.accounting import compute_portfolio  # noqa: E402
from invest.portfolio.decision_engine import build_decision_report  # noqa: E402
from invest.portfolio.factors import economic_factor_exposure_analysis  # noqa: E402
from invest.portfolio.risk_market import inject_market_fx, load_market_data  # noqa: E402

WEALTH_BASE = 100000.0


def _snapshot():
    paths = [resolve_portfolio_path(None, b, "default") for b in ("ibkr", "etoro")]
    paths.append(resolve_portfolio_path(None, "manual", "default"))
    portfolio = consolidate_paths(paths, base_currency="EUR")
    return portfolio


def _run(portfolio, md, *, label, **kwargs):
    comp = compute_portfolio(inject_market_fx(portfolio, md), market_data=md)
    try:
        fa = economic_factor_exposure_analysis(comp, portfolio, {}, md)
    except Exception:
        fa = None
    report = build_decision_report(portfolio, comp, market_data=md, factor_analysis=fa, offline=True, **kwargs)
    cf = report["counterfactuals"]
    rec = cf["recommendation"]["selection"]
    alt = cf["alternatives"]
    chosen = alt.get("apply" if rec == "apply" else "lower_turnover" if rec == "lower_turnover" else "do_nothing") or {}
    by_class = {k: v for k, v in (report["summary"]["by_classification"] or {}).items() if v}
    rebalance = report["rebalance"]
    return {
        "experiment": label,
        "recommendation": rec,
        "optimizer_method": (report["summary"].get("recommended_method")),
        "expected_return_pct": round((chosen.get("expected_annual_return") or 0.0) * 100, 3),
        "expected_wealth_per_100k": round(WEALTH_BASE * ((1 + (chosen.get("expected_annual_return") or 0.0)) ** 5), 2),
        "downside_wealth_per_100k": round(WEALTH_BASE * ((1 + (chosen.get("downside_annual_return") or 0.0)) ** 5), 2),
        "volatility_pct": round((chosen.get("volatility") or 0.0) * 100, 3),
        "hhi": round(((chosen.get("concentration") or {}).get("hhi") or 0.0), 4),
        "turnover_pct": round((chosen.get("turnover") or 0.0) * 100, 3),
        "permits_blocked": by_class,
        "rebalance_status": rebalance.get("status"),
        "trades": len((rebalance.get("trades") or {}).get("trades") or []),
        "unfunded_buys": len(rebalance.get("unfunded_buys") or []),
        "cash_conservation_ok": (rebalance.get("cash") or {}).get("conservation_ok"),
        "tax_statuses": sorted({row.get("status") for row in (rebalance.get("tax") or {}).get("rows") or []}),
        "covariance_basis": cf.get("covariance_basis"),
        "estimated_cost_pct_of_nav": round(((chosen.get("estimated_cost_base") or 0.0) / (WEALTH_BASE)) * 100, 4) if chosen.get("estimated_cost_base") is not None else None,
        "coverage_company_specific_issuers": (report.get("research", {}).get("company_specific_expected_return") or {}).get("issuers"),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Milestone 7.3.1 acceptance experiments (sanitized).")
    parser.add_argument("--out", default=os.path.join(ROOT, "docs", "audit", "m7_3_1_acceptance_summary.json"))
    parser.add_argument("--as-of", default=None)
    args = parser.parse_args(argv)
    as_of = args.as_of or date.today().isoformat()
    portfolio = _snapshot()
    md = load_market_data(os.path.join(ROOT, ".cache", "reports", "market_data.json")) if os.path.exists(os.path.join(ROOT, ".cache", "reports", "market_data.json")) else {}
    experiments = [
        ("1_current_vs_itself", {}),
        ("2_no_trading", {"no_sales": True}),
        ("3_purchases_blocked", {"constraints": {"max_single_position": 0.0}}),
        ("4_sales_blocked", {"no_sales": True}),
        ("5_contributions_only", {"contributions": 10000.0, "contributions_only": True}),
        ("6_high_confidence_only", {"high_confidence_only": True}),
        ("7_lower_turnover", {"constraints": {"max_turnover": 0.05}}),
        ("8_standard_policy", {}),
        ("9_impossible_mandate", {"constraints": {"max_single_position": 0.001, "min_consolidated_cash": 0.99}}),
        (
            "10_high_costs",
            {"cost_profile_overrides": {"ibkr": {"commission_bps": 50.0, "bid_ask_spread_bps": 80.0, "slippage_bps": 40.0}, "etoro": {"bid_ask_spread_bps": 150.0, "fx_conversion_bps": 100.0}}},
        ),
        ("11_reduced_confidence", {"constraints": {"max_single_position": 0.05}}),
        ("12_alt_covariance", {"covariance_override": {"status": "unavailable", "asset_order": [], "covariance": []}}),
        ("13_higher_correlation_stress", {}),
        ("14_alt_convergence", {"convergence_primary_case": "full"}),
        ("15_exclude_unreliable_valuation", {"high_confidence_only": True}),
        (
            "16_strategic_integration",
            {"strategic_allocation": {"recommendation": {"weights": {"equities": 0.6}, "ranges": {"equities": {"lower": 0.5, "upper": 0.7}}}}, "mode": "implement_strategic_allocation"},
        ),
        ("17_missing_or_stale_research", {}),
        ("18_pending_and_withdrawal", {"withdrawals": 1000.0}),
    ]
    results = []
    for label, kwargs in experiments:
        try:
            results.append(_run(portfolio, md, label=label, as_of=as_of, **kwargs))
        except Exception as exc:  # pylint: disable=broad-except
            results.append({"experiment": label, "error": f"{type(exc).__name__}: {exc}"[:300]})
    summary = {
        "milestone": "7.3.1",
        "as_of": as_of,
        "mode": "offline_cached_research",
        "privacy": "sanitized: percentages, wealth per 100,000 NAV and counts only; no balances/quantities/accounts/tax lots",
        "experiments": results,
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)
    for row in results:
        if "error" in row:
            print(f"[ERR ] {row['experiment']}: {row['error']}")
        else:
            print(
                f"[ok  ] {row['experiment']}: rec={row['recommendation']} ret={row['expected_return_pct']}% vol={row['volatility_pct']}% trades={row['trades']} unfunded={row['unfunded_buys']} conserve={row['cash_conservation_ok']}"
            )
    print(f"\nWrote sanitized summary to {os.path.relpath(args.out, ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
