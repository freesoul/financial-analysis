# ruff: noqa: E501
# pylint: disable=line-too-long
"""Milestone 7.2 reliability — comprehensive allocation report builder.

Assembles one report from every engine the audit requires (current portfolio,
economic environment, investor policy, acquired CMAs, strategic alternatives, the
selected strategic allocation, tactical adjustments, final proposed allocation, EUR
capital amounts, allocation bands, current-vs-proposed risk contributions, stress
comparison, Monte Carlo / block bootstrap, real & nominal returns, robustness,
no-action comparison, constraints, readiness/permissions and an evidence trail), and
renders it to Markdown and Excel. Output is written to the caller's path (gitignored
for real runs); private capital amounts only appear in that local artifact.
"""

from __future__ import annotations

from .allocation import ASSET_ORDER, _portfolio_stats, _risk_contributions, covariance_matrix
from .allocation_sim import allocation_stress, block_bootstrap_returns, default_stress_scenarios, monte_carlo_wealth, robustness_tests
from .constraints import assess_drawdown, audit_constraints

ALLOCATION_BAND = 0.05  # recommended +/- band around each proposed weight


def _pct(value) -> str:
    try:
        return f"{float(value):.1%}"
    except (TypeError, ValueError):
        return "n/a"


def _eur(value) -> str:
    try:
        return f"{float(value):,.0f}"
    except (TypeError, ValueError):
        return "n/a"


def build_allocation_report(
    *,
    profile: dict,
    cmas: dict,
    strategic: dict,
    tactical: dict,
    current_classification: dict,
    portfolio_summary: dict,
    economic_environment: dict | None = None,
    readiness: dict | None = None,
    total_nav: float | None = None,
    portfolio_return_sample: list[float] | None = None,
    horizon_years: int = 5,
) -> dict:
    """Build the full allocation report payload (structured; JSON-serialisable)."""
    selected = strategic.get("recommendation") or {}
    strategic_weights = selected.get("weights") or {}
    tactical_weights = tactical.get("tactical_weights") or strategic_weights
    current_weights = current_classification.get("coarse_weights") or {}
    inflation = float(cmas.get("inflation_assumption", 0.02) or 0.02)
    vols = {a: float((cmas["assumptions"].get(a) or {}).get("volatility_annual", 0.1)) for a in ASSET_ORDER}
    mu_central = {a: float(((cmas["assumptions"].get(a) or {}).get("horizons", {}).get(horizon_years) or {}).get("nominal_annual_central", 0.0)) for a in ASSET_ORDER}
    cov = covariance_matrix(vols)

    def _moments(weights):
        w = [float(weights.get(a, 0.0)) for a in ASSET_ORDER]
        return _portfolio_stats(w, [mu_central[a] for a in ASSET_ORDER], cov), _risk_contributions(w, cov)

    (cur_ret, cur_vol), cur_rc = _moments(current_weights)
    (prop_ret, prop_vol), prop_rc = _moments(tactical_weights)

    # Monte Carlo / bootstrap on the final proposed allocation.
    mc = monte_carlo_wealth(mu_central, vols, tactical_weights, horizon_years=horizon_years, n_sims=3000, periods_per_year=12, inflation=inflation)
    bootstrap = None
    if portfolio_return_sample and len(portfolio_return_sample) >= 12:
        bootstrap = block_bootstrap_returns(portfolio_return_sample, horizon_years=horizon_years)
    robustness = robustness_tests(mu_central, vols, tactical_weights)
    stress_proposed = allocation_stress(tactical_weights, default_stress_scenarios())
    stress_current = allocation_stress(current_weights, default_stress_scenarios()) if current_weights else {}
    drawdown = assess_drawdown(tactical_weights, mu_central, vols, horizon_years=horizon_years, inflation=inflation, investor_max_drawdown=profile.get("max_acceptable_drawdown"), n_sims=1500)

    # Capital amounts and bands.
    nav = float(total_nav) if total_nav is not None else None
    allocations = []
    for a in ASSET_ORDER:
        w = tactical_weights.get(a, 0.0)
        allocations.append(
            {
                "asset_class": a,
                "current_weight": round(current_weights.get(a, 0.0), 6),
                "strategic_weight": round(strategic_weights.get(a, 0.0), 6),
                "proposed_weight": round(w, 6),
                "band_low": round(max(0.0, w - ALLOCATION_BAND), 6),
                "band_high": round(min(1.0, w + ALLOCATION_BAND), 6),
                "capital_eur": round(w * nav, 2) if nav else None,
                "current_risk_contribution": round(cur_rc[ASSET_ORDER.index(a)], 6),
                "proposed_risk_contribution": round(prop_rc[ASSET_ORDER.index(a)], 6),
            }
        )

    no_action = {
        "current_return": round(cur_ret, 6),
        "current_vol": round(cur_vol, 6),
        "proposed_return": round(prop_ret, 6),
        "proposed_vol": round(prop_vol, 6),
        "current_real_return": round((1 + cur_ret) / (1 + inflation) - 1, 6),
        "proposed_real_return": round((1 + prop_ret) / (1 + inflation) - 1, 6),
        "delta_return": round(prop_ret - cur_ret, 6),
        "delta_vol": round(prop_vol - cur_vol, 6),
        "note": "No-action comparison uses the same CMAs and covariance; it is not a trade recommendation.",
    }

    constraints = audit_constraints(
        tactical_weights, profile=profile, portfolio_context={"previous_weights": current_weights, "restricted": {"restricted_weight": current_classification.get("restricted_weight", 0.0)}}
    )
    selection = strategic.get("selection") or {}

    report = {
        "milestone": "7.2",
        "as_of": cmas.get("as_of"),
        "base_currency": cmas.get("base_currency"),
        "horizon_years": horizon_years,
        "1_current_portfolio": {
            "weights": current_weights,
            "detailed": current_classification.get("detailed_weights"),
            "unresolved_weight": current_classification.get("unresolved_weight"),
            "portfolio": portfolio_summary,
        },
        "2_economic_environment": economic_environment or {},
        "3_investor_policy": profile,
        "4_capital_market_assumptions": {
            "current_market_informed": cmas.get("current_market_informed"),
            "data_quality": cmas.get("data_quality"),
            "anchors": cmas.get("anchors"),
            "assumptions_summary": {a: (cmas.get("assumptions", {}).get(a, {}).get("horizons", {}).get(horizon_years)) for a in ASSET_ORDER},
        },
        "5_strategic_alternatives": strategic.get("comparison"),
        "6_selected_strategic": {"method": strategic.get("recommendation_method"), "weights": strategic_weights, "selection": selection},
        "7_tactical_adjustments": {
            "adjustments": tactical.get("adjustments"),
            "tracking_error": tactical.get("tracking_error_vs_strategic"),
            "dynamic_cash_reserve": tactical.get("dynamic_cash_reserve"),
            "signals_summary": tactical.get("signals"),
        },
        "8_proposed_allocation": allocations,
        "9_risk_contributions_current_vs_proposed": [{"asset_class": a, "current": round(cur_rc[ASSET_ORDER.index(a)], 6), "proposed": round(prop_rc[ASSET_ORDER.index(a)], 6)} for a in ASSET_ORDER],
        "10_returns": {
            "expected_nominal": round(prop_ret, 6),
            "expected_real": round((1 + prop_ret) / (1 + inflation) - 1, 6),
            "current_nominal": round(cur_ret, 6),
            "current_real": round((1 + cur_ret) / (1 + inflation) - 1, 6),
            "inflation": inflation,
        },
        "11_drawdown": drawdown,
        "12_stress": {"proposed": stress_proposed, "current": stress_current},
        "13_monte_carlo": mc,
        "14_block_bootstrap": bootstrap,
        "15_robustness": robustness,
        "16_no_action_comparison": no_action,
        "17_constraints_and_limitations": {
            "constraints": constraints,
            "limitations": [
                "Asset-class level; individual-security optimization is 7.3.",
                "CMAs are anchored estimates with uncertainty, not forecasts.",
                "Empirical covariance depends on proxy history and can be short.",
                "Drawdowns are probabilistic; no maximum drawdown is guaranteed.",
                "Tactical signals depend on supplied conditions; neutral when evidence is weak.",
                "Geographic/currency/broker constraints are enforced at the security/execution layer (7.3).",
            ],
        },
        "18_readiness_and_permissions": readiness or {"note": "readiness not supplied"},
        "19_evidence_trail": {
            "cma_sources": (cmas.get("acquisition") or {}).get("inputs"),
            "covariance": strategic.get("covariance"),
            "cmas_method": cmas.get("method"),
        },
        "not_an_allocation_or_trade_recommendation": True,
    }
    return report


def render_allocation_markdown(report: dict) -> str:
    """Render the allocation report as readable Markdown."""
    lines = [f"# Portfolio allocation report (Milestone 7.2) — as of {report.get('as_of')} ({report.get('base_currency')}, horizon {report.get('horizon_years')}y)"]
    lines.append("\n> Not an allocation or trade recommendation. Read-only; no trading. Drawdowns are probabilistic.")
    cur = report["1_current_portfolio"]
    lines.append(f"\n## 1. Current portfolio\n- Unresolved/restricted weight (not allocated): {_pct(cur.get('unresolved_weight'))}")
    for a, w in (cur.get("weights") or {}).items():
        if w:
            lines.append(f"  - {a}: {_pct(w)}")
    env = report.get("2_economic_environment") or {}
    lines.append("\n## 2. Economic environment")
    if env.get("signals"):
        lines.append("- Tactical signal status (from M3 conditions): " + ", ".join(f"{k}={v}" for k, v in env["signals"].items()))
    summary = env.get("signal_summary") or {}
    if summary:
        lines.append(f"- Available: {summary.get('available_signals')}; active: {summary.get('active_signals')}; unavailable: {summary.get('unavailable_signals')}")
    for k, v in env.items():
        if isinstance(v, (str, int, float)) or v is None:
            lines.append(f"- {k}: {v}")
    pol = report["3_investor_policy"]
    lines.append(
        f"\n## 3. Investor policy\n- Horizon {pol.get('horizon_years')}y; risk tolerance {_pct(pol.get('risk_tolerance'))}, capacity {_pct(pol.get('risk_capacity'))}, max drawdown {_pct(pol.get('max_acceptable_drawdown'))}; min cash {_pct(pol.get('min_cash_fraction'))}."
    )
    cma = report["4_capital_market_assumptions"]
    lines.append(f"\n## 4. Capital market assumptions\n- Current-market-informed: **{cma.get('current_market_informed')}**; data quality: {cma.get('data_quality')}")
    lines.append("\n## 5. Strategic alternatives")
    for row in report.get("5_strategic_alternatives") or []:
        lines.append(f"- {row['method']}: ret {_pct(row['expected_return_annual'])}, vol {_pct(row['volatility_annual'])}, equities {_pct(row['equities'])}, cash {_pct(row['cash'])}")
    sel = report["6_selected_strategic"]
    lines.append(f"\n## 6. Selected strategic allocation\n- Method: **{sel.get('method')}** (selection status {(sel.get('selection') or {}).get('status')})")
    for r in (sel.get("selection") or {}).get("rationale") or []:
        lines.append(f"  - {r['candidate']}: {r['decision']} — {r['reason']}")
    tac = report["7_tactical_adjustments"]
    lines.append(f"\n## 7. Tactical adjustments\n- Tracking error vs strategic {_pct(tac.get('tracking_error'))}")
    for adj in tac.get("adjustments") or []:
        lines.append(f"  - {adj['asset_class']} {adj['tilt']:+.2%} via {adj['signal']} — {adj['evidence']}")
    if not tac.get("adjustments"):
        lines.append("  - No tactical adjustments (neutral / insufficient evidence).")
    lines.append("\n## 8. Proposed allocation")
    lines.append("| Asset class | Current | Strategic | Proposed | Band | Capital |")
    lines.append("|---|---:|---:|---:|---|---:|")
    for row in report["8_proposed_allocation"]:
        cap = _eur(row.get("capital_eur")) if row.get("capital_eur") is not None else "n/a"
        lines.append(
            f"| {row['asset_class']} | {_pct(row['current_weight'])} | {_pct(row['strategic_weight'])} | {_pct(row['proposed_weight'])} | {_pct(row['band_low'])}-{_pct(row['band_high'])} | {cap} |"
        )
    lines.append("\n## 9. Risk contributions (current vs proposed)")
    for row in report["9_risk_contributions_current_vs_proposed"]:
        lines.append(f"- {row['asset_class']}: current {_pct(row['current'])}, proposed {_pct(row['proposed'])}")
    ret = report["10_returns"]
    lines.append(
        f"\n## 10. Expected returns\n- Proposed nominal {_pct(ret['expected_nominal'])}, real {_pct(ret['expected_real'])}; current nominal {_pct(ret['current_nominal'])}, real {_pct(ret['current_real'])} (inflation {_pct(ret['inflation'])})"
    )
    dd = report["11_drawdown"]
    lines.append(
        f"\n## 11. Drawdown (simulated)\n- Median max drawdown {_pct(dd.get('median_max_drawdown'))}, p95 {_pct(dd.get('severe_drawdown_p95'))}, freq exceeding tolerance {dd.get('frequency_exceeding_tolerance')}; worst stress {dd.get('worst_stress_scenario')} {_pct(dd.get('worst_stress_return'))}; guarantee: {dd.get('guarantee')}"
    )
    lines.append("\n## 12. Stress (proposed vs current)")
    for name, data in (report["12_stress"].get("proposed") or {}).items():
        cur_ret = (report["12_stress"].get("current") or {}).get(name, {}).get("portfolio_return")
        lines.append(f"- {name}: proposed {_pct(data.get('portfolio_return'))}, current {_pct(cur_ret) if cur_ret is not None else 'n/a'}")
    mc = report["13_monte_carlo"]
    lines.append(
        f"\n## 13. Monte Carlo\n- Real terminal wealth median {mc.get('real_terminal_wealth', {}).get('median')}, p05 {mc.get('real_terminal_wealth', {}).get('p05')}, p95 {mc.get('real_terminal_wealth', {}).get('p95')}; depletion {mc.get('prob_of_depletion')}"
    )
    bs = report.get("14_block_bootstrap")
    lines.append(f"\n## 14. Block bootstrap\n- {('median ' + str(bs.get('median_cumulative_return')) + ', p05 ' + str(bs.get('p05'))) if bs else 'insufficient return history'}")
    rob = report["15_robustness"]
    lines.append(f"\n## 15. Robustness\n- Sensitivity: {rob.get('sensitivity')}")
    na = report["16_no_action_comparison"]
    lines.append(f"\n## 16. No-action comparison\n- Δ return {_pct(na['delta_return'])}, Δ vol {_pct(na['delta_vol'])} (proposed - current)")
    cl = report["17_constraints_and_limitations"]["constraints"]
    lines.append(f"\n## 17. Constraints and limitations\n- Violations: {cl['violated'] or 'none'}; all enforced/labelled: {cl['all_enforced_or_labelled']}")
    for lim in report["17_constraints_and_limitations"]["limitations"]:
        lines.append(f"  - {lim}")
    rd = report.get("18_readiness_and_permissions") or {}
    lines.append(f"\n## 18. Readiness and permissions\n- {rd.get('summary', rd)}")
    lines.append("\n## 19. Evidence trail")
    lines.append(f"- CMAs: {(report.get('19_evidence_trail') or {}).get('cmas_method')}")
    lines.append(f"- Covariance: {(report.get('19_evidence_trail') or {}).get('covariance')}")
    return "\n".join(lines) + "\n"


def allocation_workbook_sheets(report: dict) -> list[dict]:
    """Return workbook sheet definitions for Excel export."""
    alloc_rows = [["Asset class", "Current", "Strategic", "Proposed", "Band low", "Band high", "Capital EUR", "Current risk", "Proposed risk"]]
    for row in report["8_proposed_allocation"]:
        alloc_rows.append(
            [
                row["asset_class"],
                row["current_weight"],
                row["strategic_weight"],
                row["proposed_weight"],
                row["band_low"],
                row["band_high"],
                row.get("capital_eur"),
                row["current_risk_contribution"],
                row["proposed_risk_contribution"],
            ]
        )
    stress_rows = [["Scenario", "Proposed", "Current"]]
    for name, data in (report["12_stress"].get("proposed") or {}).items():
        stress_rows.append([name, data.get("portfolio_return"), (report["12_stress"].get("current") or {}).get(name, {}).get("portfolio_return")])
    alt_rows = [["Method", "Expected return", "Volatility", "Equities", "Cash"]]
    for row in report.get("5_strategic_alternatives") or []:
        alt_rows.append([row["method"], row["expected_return_annual"], row["volatility_annual"], row["equities"], row["cash"]])
    return [
        {"name": "Allocation", "rows": alloc_rows},
        {"name": "Alternatives", "rows": alt_rows},
        {"name": "Stress", "rows": stress_rows},
    ]
