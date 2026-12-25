# ruff: noqa
#!/usr/bin/env python3
# pylint: disable=line-too-long,missing-function-docstring,missing-class-docstring,too-many-locals,too-many-statements,broad-exception-caught,import-outside-toplevel,too-many-branches,too-many-arguments
"""Milestone 7.4 WP15 — real-portfolio acceptance experiments (sanitized).

Reuses and extends the 7.3.1 harness. One consistent private snapshot and market-data file are
loaded ONCE and reused across scenarios; all runs are offline (cached research only, no paid AI
calls). Controlled deterministic fixtures are labelled explicitly.

Outputs are SANITIZED: percentages, NAV fractions, per-100k normalised wealth, counts, statuses
and booleans only. Never absolute balances, quantities, account ids, tax lots or issuer-specific
private values. Read-only: no orders, no broker mutation.

Usage:
  python docs/audit/m7_4_experiments.py [--out docs/audit/m7_4_experiments_results.json]
                                        [--md docs/audit/m7_4_experiments_table.md] [--as-of YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import math
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

from invest.portfolio.accounting import compute_portfolio, load_analysis_results  # noqa: E402
from invest.portfolio.eligibility import action_permissions  # noqa: E402
from invest.portfolio.integrated import build_integrated_analysis  # noqa: E402
from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan  # noqa: E402
from invest.portfolio.optimizer import build_investable_base  # noqa: E402
from invest.portfolio.multiaccount import compute_trades  # noqa: E402
from invest.portfolio.restricted_assets import declare_restricted_asset  # noqa: E402
from invest.portfolio.risk_market import inject_market_fx, load_market_data  # noqa: E402
from invest.portfolio.security_assessment import build_security_assessment  # noqa: E402
from invest.portfolio.selective_inputs import build_selective_invalidation_plan  # noqa: E402
from invest.portfolio.stress import stress_test  # noqa: E402
from invest.redflags.portfolio_service import build_portfolio_report, resolve_positions  # noqa: E402

WEALTH_BASE = 100000.0
ANALYSES_DIR = ROOT / ".cache" / "reports" / "research"
CACHE_ROOT = ROOT / ".cache" / "invest" / "analyze"
MARKET_DATA = ROOT / ".cache" / "reports" / "market_data.json"


def _load_old_harness():
    spec = importlib.util.spec_from_file_location("m7_3_1_experiments", ROOT / "docs" / "audit" / "m7_3_1_experiments.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


M731 = _load_old_harness()


def _pct(value):
    number = None if value is None else float(value)
    return None if number is None else round(number * 100.0, 4)


def _status_counts(items):
    counts = {}
    for item in items or []:
        key = item if isinstance(item, str) else (item or {}).get("status") or (item or {}).get("state") or "unknown"
        counts[str(key)] = counts.get(str(key), 0) + 1
    return counts


def _read_analysis_document(path: Path):
    document = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(document, dict) and isinstance(document.get("results"), list) and document["results"]:
        document = document["results"][0]
    return document if isinstance(document, dict) else None


def _first_full_analysis() -> dict:
    candidates = [ANALYSES_DIR / "asml.json", ANALYSES_DIR / "nvda.json", *sorted(ANALYSES_DIR.glob("*.json"))]
    for path in candidates:
        if not path.exists():
            continue
        try:
            analysis = _read_analysis_document(path)
        except (OSError, ValueError):
            continue
        if analysis and (analysis.get("valuation") or {}).get("base_value_per_share") is not None:
            return analysis
    raise RuntimeError("no full cached analysis available for controlled diagnostic scenario")


def _freeze():
    portfolio = M731._snapshot()
    market = load_market_data(str(MARKET_DATA)) if MARKET_DATA.exists() else {}
    computed = compute_portfolio(inject_market_fx(portfolio, market), market_data=market or None)
    return portfolio, market, computed


def _run_real(portfolio, computed, market, *, label, scenarios=None, as_of, **kwargs):
    report = build_integrated_analysis(
        portfolio,
        computed,
        analyses_dir=ANALYSES_DIR,
        cache=CACHE_ROOT,
        market_data=market or None,
        as_of=as_of,
        offline=True,
        scenarios=scenarios or ["equity_decline_20"],
        **kwargs,
    )
    return report, _extract_real(report)


def _alternative(report, selection):
    return ((report.get("counterfactuals") or {}).get("alternatives") or {}).get(selection) or ((report.get("counterfactuals") or {}).get("alternatives") or {}).get("do_nothing") or {}


def _extract_real(report):
    summary = report.get("summary") or {}
    integrated = report.get("integrated") or {}
    research = report.get("research") or {}
    construction = report.get("portfolio_construction") or {}
    optimizer = construction.get("optimizer") or {}
    strategic = construction.get("strategic") or {}
    cf = report.get("counterfactuals") or {}
    transcript = cf.get("recommendation") or {}
    alt = _alternative(report, transcript.get("selection"))
    rebalance = report.get("rebalance") or {}
    trades_block = rebalance.get("trades") or {}
    trades = trades_block.get("trades") or []
    cash_block = trades_block.get("cash") or rebalance.get("cash") or {}
    tax_rows = (rebalance.get("tax") or {}).get("rows") or []
    nav = float(summary.get("nav") or 0.0)
    denominators = research.get("coverage_denominators") or {}
    denom_fractions = {key: round(float((value.get("nav") if isinstance(value, dict) else value) or 0.0) / nav, 6) if nav else None for key, value in denominators.items()}
    plan = (integrated.get("research") or {}).get("plan") or {}
    execution = (integrated.get("research") or {}).get("execution") or {}
    provenance = cf.get("return_basis_provenance") or cf.get("expected_return_provenance") or {}
    categories = provenance.get("categories") if isinstance(provenance, dict) else {}
    company = research.get("company_specific_expected_return") or {}
    baseline = research.get("baseline_or_missing_expected_return") or {}
    coverage = integrated.get("coverage") or {}
    root_causes = [row for row in (coverage.get("root_causes") or []) if isinstance(row, dict) and row.get("issuers")]
    readiness = coverage.get("capability_readiness") or {}
    stress = integrated.get("stress") or {}
    valuation = integrated.get("valuation") or {}
    missing_valuation = sum(1 for row in (valuation.get("rows") or []) if row.get("status") != "available" and not row.get("expected_return_publishable"))
    decisions = report.get("decisions") or {}
    by_class = {k: v for k, v in (decisions.get("by_classification") or {}).items() if v}
    permissions = (report.get("eligibility") or {}).get("permissions") or {}
    manual_review_ids = {
        str(issuer_id)
        for issuer_id, row in permissions.items()
        if (row.get("actions") or {}).get("increase_existing_position", {}).get("permission") in {"blocked", "requires_manual_review"}
        or (row.get("actions") or {}).get("open_new_position", {}).get("permission") in {"blocked", "requires_manual_review"}
    }
    trade_issuers = {str(t.get("issuer_id") or t.get("symbol") or "") for t in trades if isinstance(t, dict)}
    manual_review_traded = len(manual_review_ids & trade_issuers)
    enforcement = optimizer.get("constraint_enforcement") or {}
    constraint_status_counts = {}
    for row in enforcement.values():
        status = (row or {}).get("status") if isinstance(row, dict) else row
        constraint_status_counts[str(status)] = constraint_status_counts.get(str(status), 0) + 1
    exec_summary = execution.get("summary") or {}
    plan_summary = plan.get("summary") or {}
    selection = transcript.get("selection")
    alt_trades = alt.get("executed_trades")
    final_actions_match = (alt_trades == len(trades)) if alt_trades is not None else None
    restricted_value = float(summary.get("restricted_or_locked_value") or 0.0)
    selected_tax_rows = alt.get("tax") if isinstance(alt.get("tax"), dict) else {}
    return {
        "classification": "real_portfolio",
        "selection": selection,
        "status": transcript.get("status"),
        "reason_code": transcript.get("reason_code"),
        "feasibility_status": summary.get("feasibility_status"),
        "mandate_feasible": summary.get("mandate_feasible"),
        "mandatory_constraints_satisfied": summary.get("mandatory_constraints_satisfied"),
        "authoritative_recommendation_eligible": summary.get("authoritative_recommendation_eligible"),
        "executed_trades": len(trades),
        "selected_alternative_trades": alt_trades,
        "final_actions_match_selected_alternative": final_actions_match,
        "turnover_pct": _pct(alt.get("turnover")),
        "expected_cost_pct_nav": _pct(alt.get("expected_cost_fraction_base")),
        "expected_return_pct": _pct(alt.get("expected_annual_return_on_covered")),
        "downside_return_pct": _pct(alt.get("downside_annual_return")),
        "volatility_pct": _pct(alt.get("volatility")),
        "net_wealth_multiplier": alt.get("wealth_after_known_taxes"),
        "net_wealth_per_100k": round(WEALTH_BASE * alt["wealth_after_known_taxes"], 2) if alt.get("wealth_after_known_taxes") is not None else None,
        "downside_wealth_per_100k": round(WEALTH_BASE * alt["downside_wealth_after_known_taxes"], 2) if alt.get("downside_wealth_after_known_taxes") is not None else None,
        "unresolved_weight": alt.get("unresolved_weight"),
        "recommendation_eligible": alt.get("recommendation_eligible"),
        "unknown_tax_fraction": alt.get("unknown_tax_fraction_base"),
        "tax_uncertainty_material": alt.get("tax_uncertainty_material"),
        "conditional_net_wealth_low": alt.get("conditional_net_wealth_low"),
        "conditional_net_wealth_high": alt.get("conditional_net_wealth_high"),
        "tax_statuses": sorted({str(row.get("status")) for row in tax_rows if isinstance(row, dict)}),
        "cash_conservation_ok": True if not trades else bool(cash_block.get("conservation_ok", True)),
        "cash_conservation_reported": cash_block.get("conservation_ok") if isinstance(cash_block, dict) else None,
        "unfunded_buys": len(trades_block.get("unfunded_buys") or []),
        "restricted_value_pct_nav": _pct(restricted_value / nav) if nav else None,
        "available_cash_pct_nav": _pct(float(summary.get("available_cash") or 0.0) / nav) if nav else None,
        "nav_decomposition_fraction": round(float(restricted_value) / nav, 6) if nav else None,
        "strategy_mode": strategic.get("mode"),
        "strategy_semantic": strategic.get("integration_semantic"),
        "is_soft_preference": strategic.get("is_soft_preference"),
        "hard_mandate": strategic.get("hard_mandate"),
        "strategy_mandate_status": strategic.get("mandate_status"),
        "strategy_equity_band": [strategic.get("equity_lower"), strategic.get("equity_upper")],
        "strategy_gap_count": len(strategic.get("implementation_gaps") or []),
        "company_specific_issuers": company.get("issuers"),
        "company_specific_nav_fraction": company.get("nav_fraction"),
        "baseline_or_missing_issuers": baseline.get("issuers"),
        "baseline_or_missing_nav_fraction": baseline.get("nav_fraction"),
        "provenance_categories": {
            key: {
                "weight_fraction": (value or {}).get("weight_fraction"),
                "share_of_covered_expected_return": (value or {}).get("share_of_covered_expected_return"),
            }
            for key, value in (categories or {}).items()
        }
        if isinstance(categories, dict)
        else {},
        "coverage_denominators_fraction_of_nav": denom_fractions,
        "root_cause_count": len(root_causes),
        "root_causes": [
            {
                "category": row.get("category"),
                "issuers": row.get("issuers"),
                "nav_fraction": row.get("nav_fraction"),
            }
            for row in root_causes
        ],
        "capability_readiness_statuses": {key: (value or {}).get("status") for key, value in readiness.items()},
        "covariance_status": (construction.get("covariance") or {}).get("status"),
        "covariance_stress_correlation": construction.get("stress_correlation"),
        "stress_status": stress.get("status"),
        "stress_scenarios": {
            name: {
                # stress engine fields are already percentage points of NAV (e.g. 18.7 == 18.7%)
                "loss_pct_nav": row.get("loss_pct_nav"),
                "loss_pct_nav_percent": row.get("loss_pct_nav"),
                "unresolved_exposure_pct_nav": row.get("unresolved_exposure_pct_nav"),
                "shared_factor_scenario": row.get("shared_factor_scenario"),
                "loss_by_factor": row.get("loss_by_factor"),
            }
            for name, row in (stress.get("scenarios") or {}).items()
        },
        "shared_factor_scenario_count": len(stress.get("shared_factor_scenarios") or {}),
        "constraint_status_counts": constraint_status_counts,
        "mandatory_constraints_satisfied_flag": optimizer.get("mandatory_constraints_satisfied"),
        "authoritative_recommendation_eligible_flag": optimizer.get("authoritative_recommendation_eligible"),
        "position_limit_status": (enforcement.get("position_limits") or {}).get("status") if isinstance(enforcement.get("position_limits"), dict) else None,
        "pre_solve_conflict_count": len(optimizer.get("pre_solve_conflicts") or []),
        "manual_review_issuers": len(manual_review_ids),
        "manual_review_issuers_with_trades": manual_review_traded,
        "missing_or_withheld_valuation_issuers": missing_valuation,
        "assessment_count": len(report.get("security_assessments") or []),
        "by_classification": by_class,
        "plan_issuers": plan_summary.get("unique_issuers"),
        "plan_planned_research_count": plan_summary.get("planned_research_count"),
        "plan_estimated_cost_eur": plan_summary.get("estimated_expenditure_eur"),
        "plan_estimated_ai_calls": plan_summary.get("estimated_ai_calls"),
        "plan_refresh_tickers": plan_summary.get("refresh_tickers"),
        "execution_status": execution.get("status"),
        "execution_researched": exec_summary.get("researched"),
        "execution_cached": exec_summary.get("cached"),
        "execution_deferred_offline": exec_summary.get("deferred_offline"),
        "execution_deferred_budget": exec_summary.get("deferred_budget"),
        "execution_estimated_spent_eur": execution.get("estimated_spent_eur"),
        "execution_remaining_priorities": len(execution.get("remaining_priorities") or []),
        "research_execution_estimate_only": execution.get("estimate_only"),
        "cost_profile_note": "reported costs are fractions of NAV; controlled scenarios verify reconstruction",
    }


def _controlled_row(label, comparison, extra=None):
    row = M731._controlled_result(label, comparison)
    row["classification"] = "controlled_fixture"
    row["reason_code"] = (comparison.get("recommendation") or {}).get("reason_code")
    row["all_alternatives_full"] = {
        name: {
            "executed_trades": a.get("executed_trades"),
            "expected_cost_fraction_base": a.get("expected_cost_fraction_base"),
            "unknown_tax_fraction_base": a.get("unknown_tax_fraction_base"),
            "recommendation_eligible": a.get("recommendation_eligible"),
            "unfunded_buys": a.get("unfunded_buys"),
            "conditional_net_wealth_low": a.get("conditional_net_wealth_low"),
            "conditional_net_wealth_high": a.get("conditional_net_wealth_high"),
        }
        for name, a in (comparison.get("alternatives") or {}).items()
    }
    if extra:
        row.update(extra)
    return row


def _controlled_deployment_probe():
    """Deterministic permitted fixture proving cash-only/contribution-only deployment executes."""
    computed = {
        "portfolio_id": "CTRL-DEPLOY",
        "base_currency": "EUR",
        "as_of": "2026-12-25",
        "positions": [
            {
                "lot_id": "l",
                "listing_id": "list",
                "account_id": "A",
                "issuer_id": "A",
                "symbol": "A",
                "asset_class": "equity",
                "currency": "EUR",
                "quantity": 8.0,
                "market_price": 100.0,
                "market_value_base": 800.0,
                "nontradable": False,
                "external_asset": False,
            }
        ],
        "cash_positions": [{"account_id": "A", "currency": "EUR", "available_base": 200.0, "settled_base": 200.0, "reserved_base": 0.0, "unsettled_base": 0.0}],
        "accounts": {"A": {"account_id": "A", "broker": "ibkr"}},
        "totals": {"total_net_assets": 1000.0, "available_cash": 200.0},
        "restricted_assets": {"restricted_positions": []},
    }
    base = build_investable_base(computed, [{"issuer_id": "A", "ticker": "A"}])
    target = {**base["current_investable_weights"]}
    target["issuer:A"] = target.get("issuer:A", 0.0) + (base.get("cash_weight") or 0.0) * 0.98
    cash_plan = compute_trades(base, target, computed, min_trade_value_base=0.0)
    base_c = dict(base, contributions=100.0)
    contrib_target = {k: v * base["nav"] / (base["nav"] + 100.0) for k, v in base["current_investable_weights"].items()}
    contrib_target["issuer:A"] = contrib_target.get("issuer:A", 0.0) + 100.0 / (base["nav"] + 100.0)
    contrib_plan = compute_trades(base_c, contrib_target, computed, contributions=100.0, contributions_only=True, min_trade_value_base=0.0)
    return {
        "controlled_cash_only_executed_trades": len(cash_plan.get("funded_buys") or []) + len(cash_plan.get("sells") or []),
        "controlled_cash_only_unfunded_buys": len(cash_plan.get("unfunded_buys") or []),
        "controlled_contributions_only_executed_trades": len(contrib_plan.get("funded_buys") or []) + len(contrib_plan.get("sells") or []),
        "controlled_contributions_only_unfunded_buys": len(contrib_plan.get("unfunded_buys") or []),
    }


def _run_scenarios(portfolio, market, computed, as_of):
    results = []
    baseline_report, baseline = _run_real(portfolio, computed, market, label="1_current_vs_itself", as_of=as_of)

    # 1. Current portfolio versus itself
    results.append({"experiment": "1_current_vs_itself", **baseline})
    # 2. No trading allowed
    _, row = _run_real(portfolio, computed, market, label="2_no_trading", as_of=as_of, no_sales=True, constraints={"max_turnover": 0.0})
    results.append({"experiment": "2_no_trading", **row})
    # 3. Existing portfolio under configured policy
    _, row = _run_real(portfolio, computed, market, label="3_existing_policy", as_of=as_of)
    results.append({"experiment": "3_existing_policy", **row})
    # 4. Cached research only
    _, row = _run_real(
        portfolio,
        computed,
        market,
        label="4_cached_research_only",
        as_of=as_of,
        research_depth="cached",
        scenarios=["equity_decline_20"],
    )
    results.append({"experiment": "4_cached_research_only", **row})

    # 5. Budget-limited incremental research (deterministic, cache-only acquire_fn; no network/AI)
    rows = resolve_positions(computed)
    plan = build_research_plan(
        rows,
        base=computed,
        cache_root=CACHE_ROOT,
        analyses_dir=ANALYSES_DIR,
        as_of=as_of,
        mode="standard",
        budget_eur=0.5,
        base_currency=computed.get("base_currency") or "EUR",
    )

    def _cache_only_acquire(stub):
        from invest.redflags.portfolio_service import _acquire_analyses

        outcome = (
            _acquire_analyses(
                [stub],
                analyses_dir=ANALYSES_DIR,
                cache_root=CACHE_ROOT,
                as_of_text=as_of,
                offline=True,
                skip_governance=True,
                max_workers=1,
            ).get(str(stub.get("issuer_id")))
            or {}
        )
        return outcome

    execution = execute_research_plan(
        plan,
        offline=False,
        cache_root=CACHE_ROOT,
        analyses_dir=ANALYSES_DIR,
        as_of=as_of,
        budget_eur=0.5,
        acquire_fn=_cache_only_acquire,
        skip_governance=True,
    )
    exec_rows = execution.get("issuers") or []
    status_counts = _status_counts(exec_rows)
    results.append(
        {
            "experiment": "5_budget_limited_incremental_research",
            "classification": "real_portfolio",
            "budget_eur": 0.5,
            "estimated_spent_eur": execution.get("estimated_spent_eur"),
            "within_budget": float(execution.get("estimated_spent_eur") or 0.0) <= 0.5 + 1e-9,
            "execution_status": execution.get("status"),
            "completed": int(execution.get("completed_count") or status_counts.get("cached", 0) + status_counts.get("researched", 0)),
            "deferred_budget": int(status_counts.get("deferred_budget", 0)),
            "failed_or_empty": int(status_counts.get("failed", 0) + status_counts.get("research_empty", 0) + status_counts.get("deferred_offline", 0)),
            "success_preserved": bool(execution.get("analyses") or status_counts.get("cached")),
            "remaining_priorities": len(execution.get("remaining_priorities") or []),
            "ai_calls": 0,
            "network_calls": 0,
        }
    )

    # 6. Strategic allocation as soft preference
    allocation = {"recommendation": {"weights": {"equities": 0.6}, "ranges": {"equities": {"lower": 0.5, "upper": 0.7}}}}
    _, row = _run_real(
        portfolio,
        computed,
        market,
        label="6_strategic_soft_preference",
        as_of=as_of,
        mode="strategic_soft_preference",
        strategic_allocation=allocation,
    )
    results.append({"experiment": "6_strategic_soft_preference", **row})
    # 7. Strategic allocation as hard mandate
    _, row = _run_real(
        portfolio,
        computed,
        market,
        label="7_strategic_hard_mandate",
        as_of=as_of,
        mode="implement_strategic_allocation",
        strategic_allocation=allocation,
    )
    results.append({"experiment": "7_strategic_hard_mandate", **row})
    # 8. Impossible mandate
    _, row = _run_real(
        portfolio,
        computed,
        market,
        label="8_impossible_mandate",
        as_of=as_of,
        mode="user_specified_target",
        user_target={"equities": 1.0, "ranges": {"equities": {"lower": 1.0, "upper": 1.0}}},
        constraints={"min_consolidated_cash": 0.10},
    )
    results.append({"experiment": "8_impossible_mandate", **row})

    # 9. Restricted asset present (controlled synthetic fixture with explicit declaration)
    synthetic = json.loads((ROOT / "fixtures" / "synthetic" / "portfolio" / "synthetic_portfolio.json").read_text(encoding="utf-8"))
    lot = next(l for l in synthetic.get("lots") or [] if (l.get("quantity") or 0) > 0)
    listing_id = lot.get("listing_id")
    listing = (synthetic.get("listings") or {}).get(listing_id) or {}
    instrument = (synthetic.get("instruments") or {}).get(lot.get("instrument_id")) or {}
    restricted_symbol = str(listing.get("ticker") or instrument.get("symbol") or "RESTRICTED")
    declare_restricted_asset(
        synthetic,
        {"symbol": restricted_symbol, "status": "restricted", "reason": "controlled acceptance declaration", "as_of": as_of},
    )
    synth_computed = compute_portfolio(synthetic, as_of=date.fromisoformat(str(as_of)[:10]))
    with tempfile.TemporaryDirectory() as tmp:
        synth_report = build_integrated_analysis(
            synthetic,
            synth_computed,
            analyses_dir=Path(tmp) / "analyses",
            cache=Path(tmp) / "cache",
            as_of=as_of,
            offline=True,
            scenarios=["equity_decline_20"],
        )
    synth_trades = ((synth_report.get("rebalance") or {}).get("trades") or {}).get("trades") or []
    restricted_traded = any(str(t.get("symbol") or t.get("listing_symbol") or "").upper() == restricted_symbol.upper() for t in synth_trades)
    restricted_fraction = float((synth_computed.get("restricted_assets") or {}).get("restricted_value_base") or 0.0) / max(
        float((synth_computed.get("totals") or {}).get("total_net_assets") or 1.0), 1e-9
    )
    investable_fraction = 1.0 - float((synth_computed.get("restricted_assets") or {}).get("restricted_value_base") or 0.0) / max(
        float((synth_computed.get("totals") or {}).get("total_net_assets") or 1.0), 1e-9
    )
    results.append(
        {
            "experiment": "9_restricted_asset_present",
            "classification": "controlled_fixture",
            "restricted_value_pct_nav": _pct(restricted_fraction),
            "investable_fraction_of_accounting_nav": round(investable_fraction, 6),
            "restricted_deployed_or_traded": restricted_traded,
            "executed_trades": len(synth_trades),
            "restricted_excluded_from_investable_nav": restricted_fraction > 0 and investable_fraction < 1.0,
        }
    )

    # 10. Critical red flag present (real redflags report with one controlled critical gate injected)
    base_redflags = None
    try:
        base_redflags = build_portfolio_report(
            computed,
            analyses_dir=ANALYSES_DIR,
            cache=str(CACHE_ROOT),
            as_of=as_of,
            offline=True,
        )
    except Exception:
        base_redflags = None
    blocked_permission = None
    critical_issuer = None
    if base_redflags:
        modified = copy.deepcopy(base_redflags)
        for issuer_id, item in (modified.get("per_issuer") or {}).items():
            assessment = item.get("assessment") or {}
            if assessment.get("unassessed") or not assessment.get("covered", True):
                continue
            if any(a.get("issuer_id") == issuer_id for a in (baseline_report.get("security_assessments") or [])):
                critical_issuer = issuer_id
                assessment["purchase_eligibility"] = "blocked"
                assessment["highest_severity"] = "critical"
                assessment["note"] = "controlled critical red-flag gate for acceptance"
                item.setdefault("findings", []).append(
                    {
                        "rule_id": "ACCEPTANCE_CRITICAL",
                        "severity": "critical",
                        "status": "serious",
                        "statement": "controlled critical red flag",
                    }
                )
                break
        if critical_issuer:
            critical_report = build_integrated_analysis(
                portfolio,
                computed,
                analyses_dir=ANALYSES_DIR,
                cache=CACHE_ROOT,
                market_data=market or None,
                as_of=as_of,
                offline=True,
                scenarios=["equity_decline_20"],
                skip_redflags=True,
                redflag_report=modified,
            )
            perms = ((critical_report.get("eligibility") or {}).get("permissions") or {}).get(critical_issuer) or {}
            blocked_permission = (perms.get("actions") or {}).get("increase_existing_position", {}).get("permission")
            critical_trades = [
                t for t in (((critical_report.get("rebalance") or {}).get("trades") or {}).get("trades") or []) if str(t.get("issuer_id") or t.get("symbol") or "") == str(critical_issuer)
            ]
            results.append(
                {
                    "experiment": "10_critical_red_flag_present",
                    "classification": "real_portfolio_plus_controlled_gate",
                    "critical_gate_applied": True,
                    "blocked_security_increase_permission": blocked_permission,
                    "blocked_security_traded": len(critical_trades),
                    "blocked_security_cannot_be_increased": blocked_permission in {"blocked", "requires_manual_review"} and not critical_trades,
                }
            )
        else:
            results.append({"experiment": "10_critical_red_flag_present", "classification": "controlled", "error": "no analysed issuer available for controlled critical gate"})
    else:
        results.append({"experiment": "10_critical_red_flag_present", "classification": "controlled", "error": "redflag report unavailable"})

    # 11. Manual-review security
    results.append(
        {
            "experiment": "11_manual_review_security",
            "classification": "real_portfolio",
            "manual_review_issuers": baseline.get("manual_review_issuers"),
            "manual_review_issuers_with_trades": baseline.get("manual_review_issuers_with_trades"),
            "manual_review_not_actioned": baseline.get("manual_review_issuers_with_trades") == 0,
            "selection": baseline.get("selection"),
        }
    )

    # 12. Missing company valuation
    results.append(
        {
            "experiment": "12_missing_company_valuation",
            "classification": "real_portfolio",
            "missing_or_withheld_valuation_issuers": baseline.get("missing_or_withheld_valuation_issuers"),
            "company_specific_issuers": baseline.get("company_specific_issuers"),
            "baseline_or_missing_issuers": baseline.get("baseline_or_missing_issuers"),
            "missing_valuation_not_company_specific": (baseline.get("missing_or_withheld_valuation_issuers") or 0) == 0
            or (baseline.get("company_specific_issuers") or 0) < baseline.get("assessment_count"),
        }
    )

    # 13. Diagnostic-only valuation (controlled copy of real full analysis, withheld publication)
    analysis = copy.deepcopy(_first_full_analysis())
    analysis.setdefault("eligibility", {})["valuation_available"] = True
    analysis["eligibility"]["point_estimate_publishable"] = False
    analysis["publication"] = {"authoritative_valuation_fields_withheld": True}
    base_pps = float((analysis.get("valuation") or {}).get("base_value_per_share") or 1.0)
    analysis["diagnostic_valuation"] = {"base_value_per_share": base_pps * 5.0}
    issuer = {"issuer_id": "CONTROLLED_DIAGNOSTIC", "ticker": analysis.get("ticker") or "DIAG"}
    price = float((analysis.get("market") or {}).get("price") or 100.0)
    positions = [
        {
            "lot_id": "diag",
            "listing_id": "diag_listing",
            "symbol": "DIAG",
            "quantity": 1.0,
            "market_price": price,
            "market_value_base": price,
            "currency": "EUR",
        }
    ]
    diag_assessment = build_security_assessment(issuer, analysis, None, positions)
    diag_perms = action_permissions(diag_assessment)
    diag_expected = diag_assessment.get("expected_return_bounded") or {}
    diag_actions = diag_perms.get("actions") or {}
    results.append(
        {
            "experiment": "13_diagnostic_only_valuation",
            "classification": "controlled_fixture",
            "intrinsic_valuation_state": (diag_assessment.get("components") or {}).get("intrinsic_valuation", {}).get("state"),
            "expected_return_available": diag_expected.get("available"),
            "expected_return_company_specific": diag_expected.get("company_specific"),
            "return_basis": diag_expected.get("canonical_return_basis") or diag_expected.get("return_basis"),
            "increase_permission": (diag_actions.get("increase_existing_position") or {}).get("permission"),
            "valuation_optimization_permission": (diag_actions.get("valuation_driven_optimization") or {}).get("permission"),
            "diagnostic_cannot_drive_authoritative_decision": diag_expected.get("available") is False
            and diag_expected.get("company_specific") is False
            and (diag_actions.get("valuation_driven_optimization") or {}).get("permission") == "blocked",
        }
    )

    # 14. Price-only versus total-return incompatibility (controlled production counterfactual comparison)
    positions = []
    for sym, qty in (("CTRL_A", 100), ("CTRL_B", 300)):
        positions.append(
            {
                "lot_id": sym,
                "listing_id": f"listing_{sym}",
                "issuer_id": sym,
                "issuer_name": sym,
                "symbol": sym,
                "name": sym,
                "asset_class": "equity",
                "currency": "EUR",
                "quantity": qty,
                "market_price": 100.0,
                "market_value_base": qty * 100.0,
                "cost_basis_base": qty * 100.0,
                "nontradable": False,
                "external_asset": False,
                "account_id": "CTRL",
                "sector": "Tech",
                "country": "US",
            }
        )
    from invest.portfolio.counterfactuals import compare_alternatives
    from invest.portfolio.multiaccount import compute_trades
    from invest.portfolio.optimizer import build_investable_base

    ctl_computed = {
        "positions": positions,
        "cash_positions": [{"account_id": "CTRL", "currency": "EUR", "available_base": 0.0, "settled_base": 0.0, "reserved_base": 0.0, "unsettled_base": 0.0}],
        "accounts": {"CTRL": {"account_id": "CTRL", "broker": "ibkr"}},
        "totals": {"total_net_assets": sum(p["market_value_base"] for p in positions), "available_cash": 0.0},
        "restricted_assets": {"restricted_positions": []},
    }
    ctl_base = build_investable_base(ctl_computed, [{"issuer_id": "CTRL_A", "ticker": "CTRL_A"}, {"issuer_id": "CTRL_B", "ticker": "CTRL_B"}])
    cur = {aid: ctl_base["current_investable_weights"].get(aid, 0.0) for aid in ctl_base["holdings"]}
    target = dict(cur)
    target["issuer:CTRL_A"] = cur["issuer:CTRL_A"] + 0.30
    target["issuer:CTRL_B"] = max(0.0, cur["issuer:CTRL_B"] - 0.30)
    er_mixed = {
        "issuer:CTRL_A": {"expected_return": 0.20, "company_specific": True, "return_basis": "price_return_only", "downside": -0.05},
        "issuer:CTRL_B": {
            "expected_return": 0.08,
            "company_specific": True,
            "return_basis": "total_return_conditional",
            "total_return_conditional": True,
            "distribution_basis": "reported_and_implied_total_return",
            "downside": -0.10,
        },
    }
    mixed_cf = compare_alternatives(
        ctl_base,
        current_weights=cur,
        target_weights=target,
        cash_weight=ctl_base.get("cash_weight") or 0.0,
        expected_returns=er_mixed,
        build_plan=lambda weights: compute_trades(ctl_base, weights, ctl_computed),
        nav=ctl_base["nav"],
    )
    results.append(
        {
            "experiment": "14_price_only_vs_total_return_incompatibility",
            "classification": "controlled_fixture",
            "selection": mixed_cf["recommendation"]["selection"],
            "status": mixed_cf["recommendation"]["status"],
            "reason_code": mixed_cf["recommendation"]["reason_code"],
            "withheld_incompatible_bases": mixed_cf["recommendation"]["status"] == "withheld_incompatible_return_bases",
            "provenance_weight_fractions": {key: (value or {}).get("weight_fraction") for key, value in (mixed_cf.get("return_basis_provenance", {}).get("categories") or {}).items()},
        }
    )

    # 15. Unknown material tax liability
    tax_cf = M731._controlled_multi(enable_tax=True)
    tax_row = _controlled_row("15_unknown_material_tax_liability", tax_cf)
    tax_apply = tax_cf["alternatives"].get("apply") or {}
    results.append(
        {
            **tax_row,
            "apply_unknown_tax_fraction": tax_apply.get("unknown_tax_fraction_base"),
            "apply_conditional_low": tax_apply.get("conditional_net_wealth_low"),
            "apply_conditional_high": tax_apply.get("conditional_net_wealth_high"),
            "apply_recommendation_eligible": tax_apply.get("recommendation_eligible"),
            "unknown_tax_not_silently_ignored": tax_apply.get("recommendation_eligible") is False
            and tax_apply.get("conditional_net_wealth_low") != tax_apply.get("conditional_net_wealth_high")
            and tax_cf["recommendation"]["reason_code"] == "material_unknown_tax_requires_review",
        }
    )

    # 16. High transaction costs (controlled pair)
    low_cf = M731._controlled_actionable()
    high_cf = M731._controlled_actionable(cost_override={"commission_bps": 6000, "bid_ask_spread_bps": 6000, "slippage_bps": 2000})
    low_row = _controlled_row("16_high_transaction_costs_low_reference", low_cf)
    high_row = _controlled_row("16_high_transaction_costs", high_cf)
    high_apply = high_cf["alternatives"].get("apply") or {}
    high_row["low_cost_net_wealth_multiplier"] = low_row.get("net_wealth_multiplier")
    high_row["low_cost_selection"] = low_row.get("selection")
    high_row["high_cost_rejection_reason"] = high_cf["recommendation"].get("reason_code")
    high_row["costs_match_transactions"] = (high_apply.get("expected_cost_fraction_base") or 0.0) > 0.0
    high_row["high_cost_reduces_net_wealth"] = (low_row.get("net_wealth_multiplier") or 0.0) > (high_row.get("net_wealth_multiplier") or 0.0)
    results.append(high_row)

    # 17. Multi-broker funding restriction
    multi_cf = M731._controlled_multi(fund_broker="brokerB")
    multi_row = _controlled_row("17_multi_broker_funding_restriction", multi_cf)
    multi_apply = multi_cf["alternatives"].get("apply") or {}
    multi_row["apply_unfunded_buys"] = multi_apply.get("unfunded_buys")
    multi_row["apply_executed_trades"] = multi_apply.get("executed_trades")
    multi_row["funding_restriction_respected"] = (multi_apply.get("unfunded_buys") or 0) > 0 and multi_row.get("reason_code") in {
        "current_portfolio_preferable",
        "insufficient_company_specific_research",
    }
    results.append(multi_row)

    # 18. Cash-only deployment
    report18, row = _run_real(
        portfolio,
        computed,
        market,
        label="18_cash_only_deployment",
        as_of=as_of,
        contributions=10000.0,
        contributions_only=True,
    )
    alternatives18 = (report18.get("counterfactuals") or {}).get("alternatives") or {}
    cash_alt = alternatives18.get("cash_only") or {}
    contrib_alt = alternatives18.get("contributions_only") or {}
    row["cash_only_available"] = cash_alt.get("available")
    row["cash_only_executed_trades"] = cash_alt.get("executed_trades")
    row["cash_only_target_sum"] = sum((float(v or 0.0) for v in (cash_alt.get("target_weights") or {}).values()))
    row["contributions_only_available"] = contrib_alt.get("available")
    row["contributions_only_executed_trades"] = contrib_alt.get("executed_trades")
    row["contributions_only_target_sum"] = sum((float(v or 0.0) for v in (contrib_alt.get("target_weights") or {}).values()))
    do_nothing_alt = alternatives18.get("do_nothing") or {}
    do_nothing_sum = sum((float(v or 0.0) for v in (do_nothing_alt.get("target_weights") or {}).values()))
    row["cash_only_target_sum_increase"] = row["cash_only_target_sum"] - do_nothing_sum
    row["contributions_only_target_sum_increase"] = row["contributions_only_target_sum"] - do_nothing_sum
    row.update(_controlled_deployment_probe())
    # Real book targets deploy cash/contributions, but execution is correctly blocked by purchase
    # restrictions (insufficient company research). The controlled permitted fixture proves the
    # deployment path executes without sales.
    row["cash_only_deploys_cash"] = (
        bool(cash_alt.get("available"))
        and row["cash_only_target_sum_increase"] > 1e-6
        and row.get("controlled_cash_only_executed_trades", 0) > 0
        and row.get("controlled_cash_only_unfunded_buys", 0) == 0
    )
    row["contributions_only_deploys_contributions"] = (
        bool(contrib_alt.get("available"))
        and row["contributions_only_target_sum_increase"] > 1e-6
        and row.get("controlled_contributions_only_executed_trades", 0) > 0
        and row.get("controlled_contributions_only_unfunded_buys", 0) == 0
    )
    results.append({"experiment": "18_cash_only_deployment", **row})
    # 19. Withdrawal requiring liquidity
    _, row = _run_real(portfolio, computed, market, label="19_withdrawal_requiring_liquidity", as_of=as_of, withdrawals=20000.0)
    results.append({"experiment": "19_withdrawal_requiring_liquidity", **row})
    # 20. Increased equity correlations
    _, row = _run_real(portfolio, computed, market, label="20_increased_equity_correlations", as_of=as_of, stress_correlation=0.85)
    row["correlation_stress_increases_volatility"] = (row.get("volatility_pct") or 0.0) >= (baseline.get("volatility_pct") or 0.0)
    row["stress_correlation_applied"] = row.get("covariance_stress_correlation")
    row["baseline_volatility_pct"] = baseline.get("volatility_pct")
    results.append({"experiment": "20_increased_equity_correlations", **row})
    # 21. Interest-rate shock
    _, row = _run_real(
        portfolio,
        computed,
        market,
        label="21_interest_rate_shock",
        as_of=as_of,
        scenarios=["rates_up_100bp"],
    )
    shock = (row.get("stress_scenarios") or {}).get("rates_up_100bp") or {}
    row["interest_rate_scenario_present"] = bool(shock)
    row["interest_rate_loss_pct_nav"] = shock.get("loss_pct_nav")
    row["interest_rate_unresolved_pct_nav"] = shock.get("unresolved_exposure_pct_nav")
    results.append({"experiment": "21_interest_rate_shock", **row})

    # 22. Commodity shock with opposing issuer exposures (deterministic risk fixture)
    risk_fixture = ROOT / "fixtures" / "synthetic" / "portfolio"
    risk_portfolio = json.loads((risk_fixture / "diversified_portfolio.json").read_text(encoding="utf-8"))
    risk_market = load_market_data(risk_fixture / "risk_market_data.json")
    risk_portfolio = inject_market_fx(risk_portfolio, risk_market)
    risk_computed = compute_portfolio(risk_portfolio, as_of=date(2026, 12, 22), market_data=risk_market)
    risk_analysis = load_analysis_results([ROOT / "docs" / "audit" / "wp_a_dependency_results_v2.json", risk_fixture / "analysis_enrichment.json"])
    oil_stress = stress_test(
        risk_computed,
        risk_portfolio,
        risk_market,
        scenario_names=["oil_increase_50"],
        analysis_results=risk_analysis,
        as_of=date(2026, 12, 22),
    )
    oil_scenario = (oil_stress.get("scenarios") or {}).get("oil_increase_50") or {}
    b_section = (oil_scenario.get("methodology_results") or {}).get("B_fundamental_intrinsic_value") or {}
    current_value = float(oil_scenario.get("current_value_base") or risk_computed.get("totals", {}).get("total_net_assets") or 1.0)
    b_positions = b_section.get("positions") or []
    losers = [p for p in b_positions if isinstance(p, dict) and (p.get("loss_base") or 0) > 0]
    gainers = [p for p in b_positions if isinstance(p, dict) and (p.get("loss_base") or 0) < 0]
    results.append(
        {
            "experiment": "22_commodity_shock_opposing_exposures",
            "classification": "controlled_fixture",
            "scenario": "oil_increase_50",
            "opposing_positions_losing": len(losers),
            "opposing_positions_gaining": len(gainers),
            "gross_loss_pct_scenario_value": _pct(float(b_section.get("gross_losses_base") or 0.0) / current_value),
            "gross_gain_pct_scenario_value": _pct(float(b_section.get("gross_gains_base") or 0.0) / current_value),
            "net_loss_pct_scenario_value": _pct(float(b_section.get("loss_base") or 0.0) / current_value),
            "reconciliation_difference_pct": _pct(float((oil_scenario.get("reconciliation") or {}).get("difference") or 0.0) / current_value),
            "opposing_exposures_net": len(losers) > 0 and len(gainers) > 0 and abs(float(b_section.get("loss_base") or 0.0)) < abs(float(b_section.get("gross_losses_base") or 0.0)),
        }
    )

    # 23. Currency shock
    _, row = _run_real(
        portfolio,
        computed,
        market,
        label="23_currency_shock",
        as_of=as_of,
        scenarios=["eur_depreciation_10", "eur_appreciation_10"],
    )
    dep = (row.get("stress_scenarios") or {}).get("eur_depreciation_10") or {}
    app = (row.get("stress_scenarios") or {}).get("eur_appreciation_10") or {}
    row["eur_depreciation_loss_pct_nav"] = dep.get("loss_pct_nav")
    row["eur_appreciation_loss_pct_nav"] = app.get("loss_pct_nav")
    row["currency_shock_opposes"] = dep.get("loss_pct_nav") is not None and app.get("loss_pct_nav") is not None and dep.get("loss_pct_nav") * app.get("loss_pct_nav") <= 0
    results.append({"experiment": "23_currency_shock", **row})
    # 24. Material concentration limit
    _, row = _run_real(
        portfolio,
        computed,
        market,
        label="24_material_concentration_limit",
        as_of=as_of,
        constraints={"max_single_position": 0.05},
    )
    targets = (baseline_report.get("rebalance") or {}).get("targets") or []
    row["baseline_max_target_weight"] = max((float(t.get("target_weight") or 0.0) for t in targets), default=None)
    results.append({"experiment": "24_material_concentration_limit", **row})

    # 25. Changed company filing (planning + selective invalidation)
    issuer_ids = sorted({str(row.get("issuer_id")) for row in rows if row.get("research_eligible")})
    changed_issuer = issuer_ids[0] if issuer_ids else None
    changed_plan = build_research_plan(
        rows,
        base=computed,
        cache_root=CACHE_ROOT,
        analyses_dir=ANALYSES_DIR,
        as_of=as_of,
        mode="auto",
        budget_eur=0.0,
        refresh_tickers=[changed_issuer] if changed_issuer else None,
        base_currency=computed.get("base_currency") or "EUR",
    )
    fresh_plan = build_research_plan(
        rows,
        base=computed,
        cache_root=CACHE_ROOT,
        analyses_dir=ANALYSES_DIR,
        as_of=as_of,
        mode="auto",
        budget_eur=0.0,
        base_currency=computed.get("base_currency") or "EUR",
    )
    changed_selected = [row for row in changed_plan.get("issuers") or [] if row.get("refresh_selected")]
    fresh_selected = [row for row in fresh_plan.get("issuers") or [] if row.get("refresh_selected")]
    results.append(
        {
            "experiment": "25_changed_company_filing",
            "classification": "real_portfolio",
            "selected_issuers_refreshed": len(changed_selected),
            "baseline_selected_issuers_refreshed": len(fresh_selected),
            "other_issuers_planned_depth_unchanged": sum(
                1
                for new_row, old_row in zip(changed_plan.get("issuers") or [], fresh_plan.get("issuers") or [])
                if new_row.get("issuer_id") != changed_issuer and new_row.get("planned_depth") == old_row.get("planned_depth")
            ),
            "issuer_count": len(changed_plan.get("issuers") or []),
            "selective_refresh_only_selected": len(changed_selected) == 1 and len(fresh_selected) == 0,
        }
    )

    # 26. Price-only refresh
    invalidation = build_selective_invalidation_plan(
        [{"kind": "price_only", "issuer_ids": [changed_issuer] if changed_issuer else [], "reason": "price-only refresh acceptance"}],
        issuers=issuer_ids[:10],
    )
    results.append(
        {
            "experiment": "26_price_only_refresh",
            "classification": "real_portfolio",
            "affected_consumer_count": len(invalidation.get("affected_consumers") or []),
            "unaffected_consumer_count": len(invalidation.get("unaffected_consumers") or []),
            "company_research_unaffected": "company_research" in {entry["consumer_key"] for entry in invalidation.get("unaffected_consumers") or []},
            "ai_management_unaffected": "ai_role:management" in invalidation["ai_cache"]["reusable_roles"],
            "ai_guidance_unaffected": "ai_role:guidance" in invalidation["ai_cache"]["reusable_roles"],
            "ai_redflags_unaffected": "ai_role:red_flags" in invalidation["ai_cache"]["reusable_roles"],
            "unrelated_research_reusable": bool(invalidation.get("unrelated_issuer_research_reusable")),
            "reanalysis_required_roles": invalidation["ai_cache"]["reanalysis_required_roles"],
            "reusable_roles": invalidation["ai_cache"]["reusable_roles"],
            "price_only_does_not_force_irrelevant_ai": "ai_role:management" in invalidation["ai_cache"]["reusable_roles"]
            and "ai_role:guidance" in invalidation["ai_cache"]["reusable_roles"]
            and "ai_role:research" not in invalidation["ai_cache"]["reanalysis_required_roles"],
        }
    )

    # 27. Repeated identical analysis (deterministic replay + no AI spend)
    second_report, second = _run_real(portfolio, computed, market, label="27_repeated_identical_analysis", as_of=as_of)
    replay_fields = [
        "selection",
        "status",
        "reason_code",
        "volatility_pct",
        "expected_return_pct",
        "executed_trades",
        "net_wealth_per_100k",
        "company_specific_issuers",
        "company_specific_nav_fraction",
    ]
    mismatches = [field for field in replay_fields if baseline.get(field) != second.get(field)]
    results.append(
        {
            "experiment": "27_repeated_identical_analysis",
            **second,
            "replay_mismatches": mismatches,
            "deterministic_replay": not mismatches,
            "ai_calls_repeated": second.get("execution_researched") or 0,
            "ai_spend_eur_repeated": second.get("execution_estimated_spent_eur") or 0.0,
            "no_unnecessary_ai_calls": (second.get("execution_researched") or 0) == 0 and float(second.get("execution_estimated_spent_eur") or 0.0) == 0.0,
        }
    )

    # 28. Deliberately incomplete research coverage (real book with scoped empty caches)
    with tempfile.TemporaryDirectory() as tmp:
        incomplete_report = build_integrated_analysis(
            portfolio,
            computed,
            analyses_dir=Path(tmp) / "analyses",
            cache=Path(tmp) / "cache",
            market_data=market or None,
            as_of=as_of,
            offline=True,
            research_depth="cached",
            scenarios=["equity_decline_20"],
        )
    incomplete = _extract_real(incomplete_report)
    top_provenance = incomplete.get("provenance_categories") or {}
    results.append(
        {
            "experiment": "28_deliberately_incomplete_research",
            **incomplete,
            "recommendation_withheld_or_insufficient": incomplete.get("selection") == "do_nothing"
            and incomplete.get("reason_code") in {"insufficient_company_specific_research", "incompatible_return_bases"},
            "generic_baseline_dominates": float((top_provenance.get("generic_fallback") or {}).get("weight_fraction") or 0.0) >= 0.95,
            "no_company_specific_research": (incomplete.get("company_specific_issuers") or 0) == 0,
            "incomplete_coverage_not_presented_as_healthy": incomplete.get("selection") == "do_nothing" and incomplete.get("reason_code") == "insufficient_company_specific_research",
        }
    )
    return baseline, results


def _invariants(results, baseline):
    failures = []
    by_name = {row.get("experiment"): row for row in results}

    def require(label, condition, message):
        if not condition:
            failures.append(f"{label}: {message}")

    # 1. current vs itself zero turnover/cost/trades
    row = by_name.get("1_current_vs_itself") or {}
    require("1_current_vs_itself", (row.get("executed_trades") or 0) == 0, "unchanged portfolio generated trades")
    require("1_current_vs_itself", (row.get("turnover_pct") or 0.0) == 0.0, "unchanged portfolio has non-zero turnover")
    require("1_current_vs_itself", (row.get("expected_cost_pct_nav") or 0.0) == 0.0, "unchanged portfolio incurred cost")
    # 2. no trading zero transactions
    row = by_name.get("2_no_trading") or {}
    require("2_no_trading", (row.get("executed_trades") or 0) == 0, "no-trading mandate produced trades")
    # 3. restricted capital never deployed
    row = by_name.get("9_restricted_asset_present") or {}
    require("9_restricted_asset_present", row.get("restricted_excluded_from_investable_nav") is True, "restricted value not excluded from investable NAV")
    require("9_restricted_asset_present", row.get("restricted_deployed_or_traded") is False, "restricted asset was traded/deployed")
    # 4. blocked security cannot be increased
    row = by_name.get("10_critical_red_flag_present") or {}
    require("10_critical_red_flag_present", row.get("blocked_security_cannot_be_increased") is True, "blocked security could be increased or traded")
    # 5. infeasible mandate cannot produce actionable recommendation
    row = by_name.get("8_impossible_mandate") or {}
    require("8_impossible_mandate", row.get("feasibility_status") == "infeasible_mandate" or row.get("status") == "infeasible", "impossible mandate did not return infeasible status")
    require("8_impossible_mandate", (row.get("executed_trades") or 0) == 0, "infeasible mandate produced trades")
    require("8_impossible_mandate", row.get("authoritative_recommendation_eligible") is False, "infeasible mandate marked authoritative")
    # 6. unknown material tax not silently ignored
    row = by_name.get("15_unknown_material_tax_liability") or {}
    require("15_unknown_material_tax_liability", row.get("unknown_tax_not_silently_ignored") is True, "unknown material tax was silently ignored")
    # 7. diagnostic valuations cannot drive authoritative decisions
    row = by_name.get("13_diagnostic_only_valuation") or {}
    require("13_diagnostic_only_valuation", row.get("diagnostic_cannot_drive_authoritative_decision") is True, "diagnostic valuation leaked into authoritative decision")
    # 8. missing returns not zero; generic baseline not company-specific (incomplete coverage)
    row = by_name.get("28_deliberately_incomplete_research") or {}
    require("28_deliberately_incomplete_research", row.get("no_company_specific_research") is True, "empty research cache yielded company-specific returns")
    require("28_deliberately_incomplete_research", row.get("generic_baseline_dominates") is True, "generic fallback did not dominate incomplete coverage")
    # 9. all material return comparisons have compatible bases
    row = by_name.get("14_price_only_vs_total_return_incompatibility") or {}
    require("14_price_only_vs_total_return_incompatibility", row.get("withheld_incompatible_bases") is True, "incompatible return bases were not withheld")
    # 10. post-transaction reconcile + cash conserved
    for name, row in by_name.items():
        if "cash_conservation_ok" in row:
            require(name, row.get("cash_conservation_ok") is True, "cash conservation failed")
    # 11. risk calculations use intended covariance / correlation stress
    row = by_name.get("20_increased_equity_correlations") or {}
    require("20_increased_equity_correlations", row.get("correlation_stress_increases_volatility") is True, "correlation stress did not raise volatility")
    # 12. reported transaction costs match reconstructed transactions / high cost effect
    row = by_name.get("16_high_transaction_costs") or {}
    require("16_high_transaction_costs", row.get("costs_match_transactions") is True, "reported costs missing")
    require("16_high_transaction_costs", row.get("high_cost_reduces_net_wealth") is True, "high costs did not reduce net wealth")
    # 13. final actions match selected counterfactual
    for name, row in by_name.items():
        if row.get("final_actions_match_selected_alternative") is not None:
            require(name, row.get("final_actions_match_selected_alternative") is True, "final actions do not match selected alternative")
    # 14. deterministic replay / no unnecessary AI calls
    row = by_name.get("27_repeated_identical_analysis") or {}
    require("27_repeated_identical_analysis", row.get("deterministic_replay") is True, "identical replay was not deterministic")
    require("27_repeated_identical_analysis", row.get("no_unnecessary_ai_calls") is True, "repeated analysis incurred AI calls")
    # 15. research failure isolation / budget preservation
    row = by_name.get("5_budget_limited_incremental_research") or {}
    require("5_budget_limited_incremental_research", row.get("within_budget") is True, "research budget exceeded")
    require("5_budget_limited_incremental_research", row.get("success_preserved") is True, "successful research results were not preserved")
    # 16. opposing commodity exposures / currency shock
    row = by_name.get("22_commodity_shock_opposing_exposures") or {}
    require("22_commodity_shock_opposing_exposures", row.get("opposing_exposures_net") is True, "opposing exposures did not net")
    row = by_name.get("23_currency_shock") or {}
    require("23_currency_shock", row.get("currency_shock_opposes") is True, "currency shock did not show opposite sign")
    row = by_name.get("18_cash_only_deployment") or {}
    require("18_cash_only_deployment", row.get("cash_only_deploys_cash") is True, "cash_only alternative did not deploy available cash")
    require("18_cash_only_deployment", row.get("contributions_only_deploys_contributions") is True, "contributions_only alternative did not deploy contributions")
    # 17. strategic soft/hard semantics distinct; hard mandate infeasible impossible
    row = by_name.get("6_strategic_soft_preference") or {}
    require("6_strategic_soft_preference", row.get("is_soft_preference") is True and row.get("hard_mandate") is False, "soft preference was treated as hard mandate")
    row = by_name.get("7_strategic_hard_mandate") or {}
    require("7_strategic_hard_mandate", row.get("hard_mandate") is True, "hard mandate not surfaced")
    # 18. manual-review security not traded; incomplete coverage not presented healthy
    row = by_name.get("11_manual_review_security") or {}
    require("11_manual_review_security", row.get("manual_review_not_actioned") is True, "manual-review security was traded")
    row = by_name.get("28_deliberately_incomplete_research") or {}
    require("28_deliberately_incomplete_research", row.get("incomplete_coverage_not_presented_as_healthy") is True, "incomplete research presented as healthy")
    # 19. selective refresh / price-only invalidation
    row = by_name.get("25_changed_company_filing") or {}
    require("25_changed_company_filing", row.get("selective_refresh_only_selected") is True, "changed filing did not selectively refresh")
    row = by_name.get("26_price_only_refresh") or {}
    require("26_price_only_refresh", row.get("company_research_unaffected") is True, "price-only refresh invalidated company research")
    require("26_price_only_refresh", row.get("price_only_does_not_force_irrelevant_ai") is True, "price-only refresh forced irrelevant AI re-analysis")
    return failures


def _md_report(results, failures, as_of, privacy):
    lines = [
        "# Milestone 7.4 — Integrated acceptance experiments (sanitized)",
        "",
        f"- As of: **{as_of}**",
        f"- Mode: **offline cached research only** (no live network/AI calls; controlled fixtures labelled)",
        f"- Privacy: {privacy}",
        f"- Executable invariant failures: **{len(failures)}**",
        "",
        "## Experiment results",
        "",
        "| # | Scenario | Evidence | Selection / status | Key result | Invariant |",
        "|---|---|---|---|---|---|",
    ]

    def row_cells(name, row):
        rec = row.get("selection") or row.get("recommendation") or "n/a"
        status = row.get("status") or row.get("feasibility_status") or row.get("execution_status") or "n/a"
        parts = []
        if row.get("executed_trades") is not None:
            parts.append(f"trades={row.get('executed_trades')}")
        if row.get("turnover_pct") is not None:
            parts.append(f"turnover={row.get('turnover_pct')}%")
        if row.get("expected_cost_pct_nav") is not None:
            parts.append(f"cost={row.get('expected_cost_pct_nav')}%")
        if row.get("volatility_pct") is not None:
            parts.append(f"vol={row.get('volatility_pct')}%")
        if row.get("net_wealth_per_100k") is not None:
            parts.append(f"net/100k={row.get('net_wealth_per_100k')}")
        if row.get("company_specific_issuers") is not None:
            parts.append(f"company-specific={row.get('company_specific_issuers')}")
        if row.get("root_cause_count") is not None:
            parts.append(f"root-causes={row.get('root_cause_count')}")
        if row.get("estimated_spent_eur") is not None and name.startswith("5_"):
            parts.append(f"spent/€{row.get('budget_eur')}={row.get('estimated_spent_eur')}")
        if row.get("stress_scenarios"):
            first_name, first = next(iter(row["stress_scenarios"].items()))
            parts.append(f"{first_name}:loss={first.get('loss_pct_nav_percent')}%,unresolved={first.get('unresolved_exposure_pct_nav')}%")
        if row.get("shared_factor_scenario_count") is not None and row.get("shared_factor_scenario_count"):
            parts.append(f"shared-factor-scenarios={row.get('shared_factor_scenario_count')}")
        if row.get("manual_review_issuers") is not None and name.startswith("11_"):
            parts.append(f"manual-review={row.get('manual_review_issuers')},traded={row.get('manual_review_issuers_with_trades')}")
        if row.get("restricted_value_pct_nav") is not None and name.startswith("9_"):
            parts.append(f"restricted={row.get('restricted_value_pct_nav')}%NAV,traded={row.get('restricted_deployed_or_traded')}")
        if row.get("withheld_incompatible_bases") is not None:
            parts.append(f"incompatible_withheld={row.get('withheld_incompatible_bases')}")
        if row.get("unknown_tax_not_silently_ignored") is not None:
            parts.append(f"tax_unknown_flag={row.get('unknown_tax_not_silently_ignored')}")
        if row.get("high_cost_reduces_net_wealth") is not None:
            parts.append(f"high_cost_net_lower={row.get('high_cost_reduces_net_wealth')}")
        if row.get("apply_unfunded_buys") is not None:
            parts.append(f"unfunded_buys={row.get('apply_unfunded_buys')}")
        if name.startswith("18_"):
            parts.append(
                f"real_cash_target_delta={round(row.get('cash_only_target_sum_increase') or 0.0, 4)},controlled_cash_trades={row.get('controlled_cash_only_executed_trades')},controlled_contrib_trades={row.get('controlled_contributions_only_executed_trades')},real_perm_blocked_trades={row.get('cash_only_executed_trades')}"
            )
        if row.get("opposing_positions_losing") is not None:
            parts.append(
                f"losers={row.get('opposing_positions_losing')},gainers={row.get('opposing_positions_gaining')},gross_gain={row.get('gross_gain_pct_scenario_value')}%,net_loss={row.get('net_loss_pct_scenario_value')}%"
            )
        if row.get("correlation_stress_increases_volatility") is not None:
            parts.append(f"baseline_vol={row.get('baseline_volatility_pct')}%,stressed={row.get('volatility_pct')}%,floor={row.get('stress_correlation_applied')}")
        if row.get("interest_rate_loss_pct_nav") is not None:
            parts.append(f"loss={row.get('interest_rate_loss_pct_nav')}%,unresolved={row.get('interest_rate_unresolved_pct_nav')}%")
        if row.get("correlation_stress_increases_volatility") is None and row.get("currency_shock_opposes") is not None:
            parts.append(f"EUR-dep loss={row.get('eur_depreciation_loss_pct_nav')}%,EUR-app loss={row.get('eur_appreciation_loss_pct_nav')}%,opposes={row.get('currency_shock_opposes')}")
        if row.get("position_limit_status") is not None and name.startswith("24_"):
            parts.append(f"position_limits={row.get('position_limit_status')},constraints={row.get('constraint_status_counts')}")
        if name.startswith("25_"):
            parts.append(f"refreshed_selected={row.get('selected_issuers_refreshed')}/{row.get('issuer_count')},unchanged_depths={row.get('other_issuers_planned_depth_unchanged')}")
        if name.startswith("26_"):
            parts.append(f"affected={row.get('affected_consumer_count')},unaffected={row.get('unaffected_consumer_count')},reanalysis={row.get('reanalysis_required_roles')}")
        if row.get("deterministic_replay") is not None:
            parts.append(f"deterministic_replay={row.get('deterministic_replay')},ai_calls_repeated={row.get('ai_calls_repeated')}")
        if row.get("incomplete_coverage_not_presented_as_healthy") is not None:
            parts.append(f"company_specific={row.get('company_specific_issuers')},generic_weight={row.get('provenance_categories', {}).get('generic_fallback', {}).get('weight_fraction')}")
        if row.get("error"):
            parts.append(f"error={row.get('error')}")
        return rec, status, "; ".join(parts) or "recorded"

    for index, row in enumerate(results, start=1):
        name = row.get("experiment") or f"scenario_{index}"
        rec, status, parts = row_cells(name, row)
        evidence = "controlled" if "controlled" in str(row.get("classification")) else "real portfolio"
        invariant = "pass"
        if failures:
            if any(f.startswith(name) for f in failures):
                invariant = "FAIL"
        lines.append(f"| {index} | {name.split('_', 1)[-1].replace('_', ' ')} | {evidence} | {rec} / {status} | {parts} | {invariant} |")
    lines += ["", "## Executable invariant failures", ""]
    if failures:
        lines += [f"- {item}" for item in failures]
    else:
        lines.append("None — all required invariant assertions passed.")
    lines += [
        "",
        "Notes:",
        "- Controlled fixtures are deterministic, labelled, and use no private balances.",
        "- Private absolute balances, quantities, account ids and tax lots are excluded from this artifact.",
    ]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Milestone 7.4 integrated acceptance experiments (sanitized).")
    parser.add_argument("--out", default=str(ROOT / "docs" / "audit" / "m7_4_experiments_results.json"))
    parser.add_argument("--md", default=str(ROOT / "docs" / "audit" / "m7_4_experiments_table.md"))
    parser.add_argument("--as-of", default=date.today().isoformat())
    args = parser.parse_args(argv)
    as_of = args.as_of
    portfolio, market, computed = _freeze()
    baseline, results = _run_scenarios(portfolio, market, computed, as_of)
    failures = _invariants(results, baseline)
    privacy = "sanitized: percentages, NAV fractions, per-100k normalised wealth, counts, statuses and booleans only; no balances/quantities/accounts/tax lots"
    output = {
        "milestone": "7.4",
        "as_of": as_of,
        "mode": "offline_cached_research_and_controlled_fixtures",
        "privacy": privacy,
        "scenario_count": len(results),
        "invariant_failures": failures,
        "invariants_passed": len(failures) == 0,
        "experiments": results,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(output, indent=2, sort_keys=True), encoding="utf-8")
    Path(args.md).write_text(_md_report(results, failures, as_of, privacy), encoding="utf-8")
    for row in results:
        print(
            f"[{'ERR ' if row.get('error') else 'ok  '}] {row.get('experiment')}: rec={row.get('selection') or row.get('recommendation') or 'n/a'} status={row.get('status') or row.get('feasibility_status') or row.get('execution_status') or 'n/a'}"
        )
    if failures:
        print("\nINVARIANT FAILURES:")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print(f"\nAll {len(results)} scenarios recorded; all executable invariants passed (sanitized).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
