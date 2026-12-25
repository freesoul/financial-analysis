# pylint: disable=line-too-long,too-many-locals,too-many-branches,too-many-statements,too-many-arguments,too-many-return-statements,import-outside-toplevel
"""Milestone 7.4 WP14 — unified integrated portfolio analysis and reporting.

One production workflow composes the existing engines (research orchestration, red flags,
fundamental valuation, expected returns, risk/covariance, economic exposure, shared-factor
stress, strategic allocation, optimization constraints, transaction simulation and
counterfactuals) into a single private report rendered coherently as JSON, Markdown and Excel.

The report is intentionally private: absolute balances, positions, tax lots and broker details
are written only under the gitignored cache directory. Public documentation/audit artifacts
contain only sanitized aggregates and counts.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ..redflags.portfolio_service import DEFAULT_ANALYSES_DIR, DEFAULT_CACHE_DIR
from ..reporting.render import report_to_json
from ..valuation.workbook import write_xlsx
from .decision_engine import build_decision_report
from .factors import economic_factor_exposure_analysis
from .research_orchestration import build_research_plan, execute_research_plan
from .selective_inputs import build_selective_invalidation_plan
from .stress import default_stress_scenarios, stress_test

INTEGRATED_SCHEMA = "m7_4_integrated_portfolio_analysis_v1"
DEFAULT_SCENARIOS = (
    "equity_decline_20",
    "global_recession",
    "stagflation",
    "rates_up_100bp",
    "semiconductor_decline_40",
    "ai_capex_contraction",
    "taiwan_supply_chain_disruption",
    "oil_increase_50",
    "crypto_collapse_60",
)

REPORT_SECTIONS = (
    (1, "Executive summary"),
    (2, "Inputs and provenance"),
    (3, "Accounting and NAV reconciliation"),
    (4, "Data quality and disclosures"),
    (5, "Research plan and automatic acquisition"),
    (6, "Coverage funnel and missing-evidence root causes"),
    (7, "Company findings"),
    (8, "Economic exposure and dependency graph"),
    (9, "Industry and strategic groups"),
    (10, "Fundamental scenarios"),
    (11, "Valuation ranges"),
    (12, "Expected returns"),
    (13, "Risk and covariance"),
    (14, "Integrated stress testing"),
    (15, "Strategic allocation"),
    (16, "Feasibility and optimization methods"),
    (17, "Constraint enforcement statuses"),
    (18, "Recommended portfolio and security weights"),
    (19, "Transactions, costs, funding and tax lots"),
    (20, "Counterfactuals and alternatives"),
    (21, "Final recommendation, limitations and matters requiring review"),
    (22, "Reproducibility and provenance"),
)


def _num(value):
    try:
        if value is None or isinstance(value, bool):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _round(value, digits=6):
    number = _num(value)
    return None if number is None else round(number, digits)


def _analysis_map_for_positions(computed: dict, execution_analyses: dict, provided: dict | None = None) -> dict:
    """Key acquired analyses by every position identifier the risk/stress engines consult."""
    result: dict = {}
    for key, value in (provided or {}).items():
        if isinstance(value, dict):
            result[str(key).upper()] = value
    analyses = execution_analyses or {}
    positions = computed.get("positions") or []
    for position in positions:
        issuer_id = str(position.get("issuer_id") or "")
        analysis = analyses.get(issuer_id)
        if analysis is None:
            ticker = str(position.get("symbol") or position.get("ticker") or "").upper()
            for candidate in (ticker, issuer_id.upper()):
                if candidate in analyses:
                    analysis = analyses[candidate]
                    break
        if analysis is None:
            # match against identity ticker/name
            for record in analyses.values():
                identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
                tickers = {str(record.get("ticker") or "").upper(), str(identity.get("ticker") or "").upper()}
                if issuer_id.upper() in tickers or ticker in tickers:
                    analysis = record
                    break
        if analysis is None:
            continue
        for key in (position.get("listing_id"), position.get("symbol"), position.get("issuer_id"), position.get("instrument_id")):
            if key is not None:
                result[str(key).upper()] = analysis
    return result


def _summarize_stress(stress_result: dict | None, scenarios: list[str] | tuple[str, ...] | None = None) -> dict:
    if not stress_result:
        return {"status": "unavailable", "reason": "no market data supplied", "scenarios": {}}
    definitions = default_stress_scenarios()
    rows = {}
    for name, scenario in (stress_result.get("scenarios") or {}).items():
        if not isinstance(scenario, dict):
            continue
        definition = definitions.get(name) or {}
        factor_shocks = definition.get("factor_shocks") or {}
        rows[name] = {
            "label": scenario.get("label") or definition.get("label") or name,
            "applicable": scenario.get("applicable"),
            "methodology": scenario.get("methodology"),
            "transmitted_to_market_value": scenario.get("transmitted_to_market_value"),
            "loss_base": _round(scenario.get("loss_base"), 2),
            "loss_pct_nav": _round(scenario.get("loss_pct_nav"), 4),
            "loss_by_factor": scenario.get("loss_by_factor"),
            "loss_by_asset_class": scenario.get("loss_by_asset_class"),
            "factor_shocks": factor_shocks,
            "shared_factor_scenario": bool(factor_shocks),
            "unresolved_stress_risks": scenario.get("unresolved_stress_risks"),
            "unresolved_exposure_base": _round(scenario.get("unresolved_exposure_base"), 2),
            "unresolved_exposure_pct_nav": _round(scenario.get("unresolved_exposure_pct_nav"), 4),
            "does_not_imply_zero_impact_for_unresolved": scenario.get("does_not_imply_zero_impact_for_unresolved"),
        }
    shared = {name: row for name, row in rows.items() if row.get("shared_factor_scenario")}
    worst = max(
        ((name, row) for name, row in rows.items() if row.get("loss_base") is not None),
        key=lambda item: float(item[1].get("loss_base") or 0.0),
        default=(None, None),
    )
    return {
        "status": stress_result.get("status") or "computed",
        "scenario_names": list(rows.keys()),
        "scenarios": rows,
        "shared_factor_scenarios": shared,
        "worst_scenario": {"name": worst[0], **(worst[1] or {})} if worst[0] else None,
        "unresolved_stress_risks": stress_result.get("unresolved_stress_risks"),
        "note": stress_result.get("note") or "Unresolved exposures are reported explicitly and are not treated as zero impact.",
    }


def _summarize_factors(factor_analysis: dict | None, *, nav: float | None = None) -> dict:
    if not factor_analysis:
        return {"status": "unavailable", "reason": "market data or factor inputs unavailable", "factor_exposures": {}, "shared_factors": []}
    rows = []
    exposures = factor_analysis.get("factor_exposures") or {}
    for factor_id, row in exposures.items():
        if not isinstance(row, dict):
            continue
        allocated = row.get("allocated_exposure_base")
        pct_nav = row.get("allocated_exposure_pct_nav")
        if pct_nav is None and nav and allocated is not None:
            pct_nav = float(allocated) / float(nav)
        rows.append(
            {
                "factor_id": factor_id,
                "label": row.get("label"),
                "allocated_exposure_base": allocated,
                "allocated_exposure_pct_nav": _round(pct_nav, 6),
                "unresolved_risk": row.get("unresolved_risk"),
                "positions": row.get("positions") or row.get("contributors"),
                "evidence": row.get("evidence"),
            }
        )
    rows.sort(key=lambda row: abs(float(row.get("allocated_exposure_base") or 0.0)), reverse=True)
    shared = [row for row in rows if len(row.get("positions") or []) > 1 or row.get("unresolved_risk")]
    return {
        "status": factor_analysis.get("status") or "computed",
        "factor_exposures": {row["factor_id"]: row for row in rows},
        "factor_exposure_rows": rows,
        "shared_factors": shared[:15],
        "dependency_summary": factor_analysis.get("dependency_summary") or factor_analysis.get("summary"),
        "missing_dependencies": factor_analysis.get("missing_exposures") or factor_analysis.get("unresolved"),
        "note": factor_analysis.get("note"),
    }


def _company_findings(assessments: list[dict], decisions: dict | None = None) -> dict:
    decisions_by_issuer = {str(item.get("issuer_id") or item.get("ticker")): item for item in ((decisions or {}).get("decisions") or []) if isinstance(item, dict)}
    categories: dict[str, dict] = {}
    per_issuer = []
    for assessment in assessments or []:
        issuer_id = str(assessment.get("issuer_id") or assessment.get("ticker"))
        components = assessment.get("components") or {}
        states = {}
        notes = {}
        for key, value in components.items():
            if isinstance(value, dict):
                state = value.get("state") or value.get("status")
                if state is not None:
                    states[key] = state
                for note_key in ("reason", "note", "summary"):
                    if value.get(note_key):
                        notes[key] = str(value.get(note_key))[:300]
                        break
        decision = decisions_by_issuer.get(issuer_id) or {}
        expected = assessment.get("expected_return_bounded") or {}
        per_issuer.append(
            {
                "issuer_id": issuer_id,
                "ticker": assessment.get("ticker") or assessment.get("analysis_ticker"),
                "issuer_name": assessment.get("issuer_name"),
                "status": assessment.get("status"),
                "reason": assessment.get("reason"),
                "classification": decision.get("classification"),
                "action_type": decision.get("action_type"),
                "reasoning": decision.get("economic_rationale") or decision.get("reason"),
                "principal_risks": decision.get("principal_risks") or [],
                "counter_thesis": decision.get("counter_thesis") or [],
                "component_states": states,
                "component_notes": notes,
                "red_flags_state": (components.get("red_flags") or {}).get("state") if isinstance(components.get("red_flags"), dict) else None,
                "expected_return_basis": expected.get("canonical_return_basis") or expected.get("return_basis"),
                "expected_return_company_specific": bool(expected.get("company_specific")),
                "eligibility": assessment.get("eligibility"),
            }
        )
        for key, state in states.items():
            entry = categories.setdefault(key, {"categories": key, "issuers": 0, "available_or_partial": 0, "notable": 0, "examples": []})
            entry["issuers"] += 1
            if state in {"available", "partial"}:
                entry["available_or_partial"] += 1
            if notes.get(key):
                entry["notable"] += 1
                if len(entry["examples"]) < 5:
                    entry["examples"].append({"issuer_id": issuer_id, "state": state, "note": notes[key]})
    return {
        "categories": {key: value for key, value in sorted(categories.items())},
        "per_issuer": per_issuer,
        "note": (
            "Red flags, management, guidance, thesis, capital allocation, financial quality, "
            "competitive position and economic validation are reported from the same acquisition "
            "used for expected returns; unavailable evidence is never treated as healthy."
        ),
    }


def _valuation_summary(assessments: list[dict]) -> dict:
    rows = []
    for assessment in assessments or []:
        components = assessment.get("components") or {}
        intrinsic = components.get("intrinsic_valuation") or {}
        price = components.get("listing_price") or {}
        uncertainty = components.get("valuation_uncertainty") or {}
        dispersion = components.get("method_dispersion") or {}
        reverse = components.get("reverse_dcf") or {}
        bounded = assessment.get("expected_return_bounded") or {}
        rows.append(
            {
                "issuer_id": assessment.get("issuer_id"),
                "ticker": assessment.get("ticker"),
                "status": assessment.get("status"),
                "reason": assessment.get("reason"),
                "valuation_state": intrinsic.get("state") or intrinsic.get("valuation_status"),
                "base_value_per_share": intrinsic.get("base_value_per_share"),
                "valuation_currency": assessment.get("valuation_currency"),
                "market_price": price.get("price"),
                "market_price_currency": price.get("currency") or assessment.get("price_currency"),
                "upside_to_base": _round(
                    (float(intrinsic.get("base_value_per_share")) / float(price.get("price")) - 1.0) if _num(intrinsic.get("base_value_per_share")) and _num(price.get("price")) else None
                ),
                "uncertainty": {
                    "confidence_label": uncertainty.get("confidence_label"),
                    "confidence_score": uncertainty.get("confidence_score"),
                    "uncertainty_band": uncertainty.get("uncertainty_band"),
                    "method_dispersion": dispersion.get("dispersion_pct"),
                },
                "reverse_dcf": reverse,
                "expected_return_publishable": bounded.get("point_estimate_publishable"),
                "valuation_withheld": (assessment.get("expected_returns") or {}).get("valuation_withheld"),
                "missing_information": intrinsic.get("missing_information") or [],
                "unresolved_claims": intrinsic.get("unresolved_claims") or [],
            }
        )
    return {
        "issuers": len(rows),
        "rows": rows,
        "note": "Valuation ranges preserve method dispersion, conditional status and unresolved claims; withheld valuations are not promoted to point estimates.",
    }


def _expected_return_summary(assessments: list[dict], provenance: dict | None) -> dict:
    rows = []
    for assessment in assessments or []:
        bounded = assessment.get("expected_return_bounded") or {}
        full = assessment.get("expected_returns") or {}
        rows.append(
            {
                "issuer_id": assessment.get("issuer_id"),
                "ticker": assessment.get("ticker"),
                "available": bounded.get("available"),
                "expected_return_annual": bounded.get("expected_return"),
                "downside": bounded.get("downside"),
                "upside": bounded.get("upside"),
                "confidence": bounded.get("confidence"),
                "return_basis": bounded.get("return_basis"),
                "canonical_return_basis": bounded.get("canonical_return_basis") or full.get("canonical_return_basis"),
                "total_return_conditional": bounded.get("total_return_conditional"),
                "distribution_available": full.get("distribution_available"),
                "distribution_basis": full.get("distribution_basis"),
                "company_specific": bounded.get("company_specific"),
                "point_estimate_publishable": full.get("point_estimate_publishable"),
                "horizon_years": bounded.get("horizon_years") or full.get("headline_horizon_years"),
                "horizons_supported": full.get("horizons_supported"),
                "horizons": full.get("horizons"),
                "expected_return_cumulative": full.get("expected_return_cumulative"),
                "downside_return_cumulative": full.get("downside_return_cumulative"),
                "upside_return_cumulative": full.get("upside_return_cumulative"),
                "uncertainty": full.get("uncertainty") or full.get("uncertainty_band"),
                "share_count_audit": full.get("share_count_audit"),
            }
        )
    return {
        "issuers": len(rows),
        "rows": rows,
        "provenance": provenance,
        "note": "Annualized and cumulative horizons are reported separately with basis, provenance and share-count audit; price-only returns are not presented as total shareholder returns.",
    }


def _input_provenance(portfolio: dict, computed: dict, report: dict, execution: dict, plan: dict) -> dict:
    accounts = []
    for account in portfolio.get("accounts") or []:
        if isinstance(account, dict):
            accounts.append(
                {
                    "account_id": account.get("account_id"),
                    "broker": account.get("broker"),
                    "base_currency": account.get("base_currency"),
                    "as_of": account.get("as_of") or account.get("statement_date"),
                    "session_status": account.get("session_status") or account.get("status"),
                }
            )
    prices = []
    for position in computed.get("positions") or []:
        prices.append(
            {
                "symbol": position.get("symbol"),
                "listing_id": position.get("listing_id"),
                "price_date": position.get("price_date") or position.get("price_as_of"),
                "price_source": position.get("price_source") or position.get("price_provider"),
                "price_currency": position.get("price_currency") or position.get("currency"),
                "accounting_date": position.get("accounting_date") or position.get("as_of"),
            }
        )
    acquisitions = (report.get("research") or {}).get("acquisition_diagnostics") or {}
    return {
        "portfolio_id": portfolio.get("portfolio_id") or computed.get("portfolio_id"),
        "as_of": report.get("as_of"),
        "base_currency": report.get("base_currency"),
        "broker_accounts": accounts,
        "fx_rates_present": bool(portfolio.get("fx_rates")),
        "fx_provenance": portfolio.get("fx_rates_metadata") or portfolio.get("fx_provenance"),
        "corporate_actions": portfolio.get("corporate_actions") or [],
        "position_prices": prices,
        "research_cache_reused": {
            "succeeded": acquisitions.get("succeeded"),
            "attempted": acquisitions.get("attempted"),
            "success_by_source": acquisitions.get("success_by_source"),
            "cache_match_basis_counts": acquisitions.get("cache_match_basis_counts"),
            "schema_status_counts": acquisitions.get("schema_status_counts"),
        },
        "research_plan_estimated_cost_eur": (plan.get("summary") or {}).get("estimated_expenditure_eur") if isinstance(plan, dict) else None,
        "research_execution_summary": (execution or {}).get("summary"),
        "tax_jurisdiction": report.get("tax") or (report.get("rebalance") or {}).get("tax"),
        "restricted_declarations": (report.get("disclosures") or {}).get("restricted_assets"),
        "corporate_action_staleness": (report.get("disclosures") or {}).get("corporate_actions") or "not separately surfaced",
        "analysis_schema_status": acquisitions.get("schema_status_counts"),
    }


def _limitations(report: dict, execution: dict, stress_summary: dict) -> list[str]:
    out: list[str] = []
    disclosures = report.get("disclosures") or {}
    fx_conversion = disclosures.get("fx_conversion") or {}
    if fx_conversion.get("status") == "incomplete" or (fx_conversion.get("missing_fx_error_count") or 0) > 0:
        currencies_text = ", ".join(fx_conversion.get("currencies") or []) or "unknown"
        out.append(
            "FX conversion is incomplete: "
            f"{fx_conversion.get('missing_fx_error_count')} missing-FX value(s) for currencies "
            f"{currencies_text} were excluded from base-currency NAV/weights; supply --market-data "
            "or FX rates. NAV and weights cover included lots only."
        )
    reconciliation_errors = [
        row
        for row in ((report.get("integrated") or {}).get("data_quality") or {}).get("computed_data_quality", {}).get("errors") or []
        if isinstance(row, dict) and "reconcil" in str(row.get("type") or "")
    ]
    if reconciliation_errors:
        out.append(f"{len(reconciliation_errors)} broker reconciliation discrepancy(ies) are reported in data quality; reconcile broker totals before executing transactions.")
    if disclosures.get("stale_broker_sessions"):
        out.append(f"{len(disclosures['stale_broker_sessions'])} broker session(s) are stale relative to the requested as-of cutoff.")
    if disclosures.get("stale_prices"):
        out.append(f"{len(disclosures['stale_prices'])} price(s) are stale relative to the freshness threshold.")
    if disclosures.get("restricted_assets"):
        out.append("Restricted/locked assets are preserved and never sold or treated as spendable capital.")
    root_causes = (report.get("research") or {}).get("missing_coverage_root_causes") or []
    nonempty = [row for row in root_causes if isinstance(row, dict) and row.get("issuers")]
    for row in nonempty[:8]:
        out.append(f"Missing coverage root cause `{row.get('category')}` affects {row.get('issuers')} issuer(s).")
    training = (execution or {}).get("summary") or {}
    if training.get("deferred_offline"):
        out.append(f"{training['deferred_offline']} issuer(s) had research deferred because execution was offline or cached-only.")
    if training.get("deferred_budget"):
        out.append(f"{training['deferred_budget']} issuer(s) were deferred by the deterministic research budget cap; completed work was preserved.")
    if stress_summary.get("status") == "unavailable":
        out.append("Integrated stress testing is unavailable because market data was not supplied; no zero-impact assumption is made.")
    provenance = (report.get("counterfactuals") or {}).get("expected_return_provenance") or (report.get("research") or {}).get("expected_return_provenance")
    if isinstance(provenance, dict):
        company_fraction = provenance.get("company_specific_weight_fraction") or provenance.get("company_specific_financial_research_weight_fraction")
        if company_fraction is not None and company_fraction < 0.5:
            out.append(f"Company-specific research covers only {float(company_fraction):.1%} of weighted expected return; the current portfolio is not presented as proven optimal.")
    if not out:
        out.append("No material limitation detected in the surfaced inputs; this is not a guarantee that hidden inputs are complete.")
    return out


def build_integrated_analysis(
    portfolio: dict,
    computed: dict,
    *,
    analyses_dir: str | Path | None = DEFAULT_ANALYSES_DIR,
    cache: str | Path | None = DEFAULT_CACHE_DIR,
    market_data: dict | None = None,
    factor_analysis: dict | None = None,
    as_of: str | None = None,
    offline: bool = True,
    ai_client=None,
    budget_eur: float = 0.0,
    research_budget_eur: float | None = None,
    research_depth: str = "auto",
    refresh_tickers=None,
    refresh_missing: bool = False,
    force_refresh: bool = False,
    estimate_only: bool = False,
    state_path: str | Path | None = None,
    scenarios: list[str] | tuple[str, ...] | None = None,
    risk_config: dict | None = None,
    analysis_results: dict | None = None,
    **decision_kwargs,
) -> dict:
    """Build the unified 7.4 portfolio analysis report (private, JSON-serializable)."""
    as_of_text = as_of or computed.get("as_of") or datetime.now(UTC).date().isoformat()
    cache_root = Path(cache) if cache else DEFAULT_CACHE_DIR
    analyses_root = Path(analyses_dir) if analyses_dir else DEFAULT_ANALYSES_DIR
    base_currency = computed.get("base_currency") or portfolio.get("base_currency") or "EUR"

    depth_mode = str(research_depth or "auto")
    if depth_mode in {"cached-only", "cached_only", "cached"}:
        depth_mode = "cached_only"
    research_cap = float(research_budget_eur) if research_budget_eur is not None else (float(budget_eur or 0.0) if not offline and depth_mode != "cached_only" else 0.0)

    # 1. Research plan (always deterministic/estimate-only; no paid call is made here).
    plan = build_research_plan(
        computed,
        base=computed,
        cache_root=cache_root,
        analyses_dir=analyses_root,
        as_of=as_of_text,
        mode=depth_mode,
        budget_eur=research_cap,
        refresh_tickers=refresh_tickers,
        full_refresh=force_refresh,
        base_currency=base_currency,
    )
    if refresh_missing and not force_refresh:
        missing_ids = [row.get("issuer_id") or row.get("ticker") for row in (plan.get("issuers") or []) if row.get("cache_status") != "available_current"]
        if missing_ids:
            plan = build_research_plan(
                computed,
                base=computed,
                cache_root=cache_root,
                analyses_dir=analyses_root,
                as_of=as_of_text,
                mode=depth_mode,
                budget_eur=research_cap,
                refresh_tickers=missing_ids,
                full_refresh=False,
                base_currency=base_currency,
            )
    # 2. Execute the plan (offline or live if permitted and budgeted). In plan/estimate-only mode the
    # research execution is forced cache-only so planning never incurs paid expenditure.
    execution = execute_research_plan(
        plan,
        offline=True if estimate_only else bool(offline),
        ai_client=None if estimate_only else ai_client,
        cache_root=cache_root,
        analyses_dir=analyses_root,
        as_of=as_of_text,
        budget_eur=0.0 if estimate_only else research_cap,
        state_path=state_path,
        skip_governance=True,
    )
    if estimate_only:
        # Retain the plan's cached availability; execution above used cached-only lookups.
        execution["estimate_only"] = True
        execution["note"] = "estimate-only plan: no new research or AI expenditure was executed."
    estimated_spend = float(execution.get("estimated_spent_eur") or 0.0)
    remaining_budget = max(0.0, float(budget_eur or 0.0) - estimated_spend) if not offline else 0.0

    # Build a position-keyed analysis map for factors/stress without re-running acquisition.
    analysis_map = _analysis_map_for_positions(computed, execution.get("analyses") or {}, analysis_results)
    if factor_analysis is None and market_data:
        try:
            factor_analysis = economic_factor_exposure_analysis(computed, portfolio, analysis_map, market_data)
        except Exception:  # pylint: disable=broad-except
            factor_analysis = None

    # 3. Decision engine reuses the executed research outcomes (no duplicate acquisition/budget).
    report = build_decision_report(
        portfolio,
        computed,
        analyses_dir=analyses_root,
        cache=cache_root,
        market_data=market_data,
        factor_analysis=factor_analysis,
        as_of=as_of_text,
        offline=offline,
        ai_client=None if estimate_only else ai_client,
        budget_eur=remaining_budget if (ai_client is not None and not estimate_only) else 0.0,
        research_plan_result=plan,
        research_execution=execution,
        **decision_kwargs,
    )
    report["command"] = "analyze"
    report["view"] = "analyze"
    report["milestone"] = "7.4"
    report["schema_version"] = INTEGRATED_SCHEMA
    report["status"] = "estimate_only" if estimate_only else "complete"

    # 4. Integrated economic exposure and shared-factor stress testing.
    stress_summary = {"status": "unavailable", "reason": "no market data supplied", "scenarios": {}, "shared_factor_scenarios": {}}
    if market_data:
        try:
            selected_scenarios = list(scenarios) if scenarios else list(DEFAULT_SCENARIOS)
            stress_result = stress_test(
                computed,
                portfolio,
                market_data,
                scenario_names=selected_scenarios,
                analysis_results=analysis_map,
                config=risk_config,
                as_of=None,
            )
            stress_summary = _summarize_stress(stress_result, selected_scenarios)
        except Exception as exc:  # pylint: disable=broad-except
            stress_summary = {"status": "error", "reason": f"{type(exc).__name__}: {str(exc)[:240]}", "scenarios": {}, "shared_factor_scenarios": {}}
    factor_summary = _summarize_factors(factor_analysis, nav=_num((report.get("summary") or {}).get("nav")))

    # 5. Structured sections (all derived from the same canonical report values).
    assessments = report.get("security_assessments") or []
    research = report.get("research") or {}
    construction = report.get("portfolio_construction") or {}
    optimizer = construction.get("optimizer") or {}
    strategic = construction.get("strategic") or {}
    counterfactuals = report.get("counterfactuals") or {}
    recommendation = counterfactuals.get("recommendation") or {}
    provenance = report.get("sources_provenance") or _input_provenance(portfolio, computed, report, execution, plan)
    invalidation_plan = build_selective_invalidation_plan(
        [{"kind": "price_only", "assets": []}],
        issuers=sorted({str(a.get("issuer_id")) for a in assessments if a.get("issuer_id")}),
    )
    research_coverage = {
        "capabilities_by_issuer_and_nav": research.get("capabilities_by_issuer_and_nav"),
        "company_specific_expected_return": research.get("company_specific_expected_return"),
        "baseline_or_missing_expected_return": research.get("baseline_or_missing_expected_return"),
        "denominators": research.get("coverage_denominators"),
        "funnel": research.get("coverage_funnel"),
        "root_causes": research.get("missing_coverage_root_causes"),
        "secondary_root_causes": research.get("secondary_coverage_root_causes"),
        "capability_readiness": research.get("capability_readiness"),
    }
    research_summary = {
        "plan": plan,
        "execution": {
            "status": execution.get("status"),
            "offline": execution.get("offline"),
            "budget_eur": execution.get("budget_eur"),
            "estimated_spent_eur": execution.get("estimated_spent_eur"),
            "summary": execution.get("summary"),
            "remaining_priorities": execution.get("remaining_priorities"),
            "issuers": execution.get("issuers"),
            "estimate_only": execution.get("estimate_only", False),
            "note": execution.get("note"),
        },
        "note": "Research planning, estimates, execution and remaining priorities are shared across the entire portfolio; cached work is reused and budget exhaustion preserves completed work.",
    }
    risk_summary = {
        "covariance": construction.get("covariance"),
        "covariance_fingerprint": construction.get("covariance_fingerprint"),
        "stress_correlation": construction.get("stress_correlation"),
        "optimizer_covariance_notes": optimizer.get("covariance_notes"),
        "note": "Risk sources, covariance proxy substitutions, missing observations and limitations are reported explicitly; backtested volatility is not a forecast.",
    }
    economic_summary = {
        "factors": factor_summary,
        "stress": stress_summary,
        "note": (
            "Economic exposures and shared-factor stress scenarios are transmitted through the "
            "shared factor/dependency graph across all holdings; unresolved sensitivities are "
            "reported, never assumed to have zero impact."
        ),
    }
    strategic_summary = {
        **strategic,
        "mode": strategic.get("mode") or decision_kwargs.get("mode"),
        "integration_semantic": strategic.get("integration_semantic"),
        "equity_band": {"lower": strategic.get("equity_lower"), "upper": strategic.get("equity_upper")},
        "gaps": strategic.get("implementation_gaps"),
        "whole_portfolio_vs_sleeve": strategic.get("target_scope_note") or "targets are fractions of NAV; the equity sleeve is not renormalised to the whole portfolio",
        "security_weights": (report.get("rebalance") or {}).get("targets"),
    }
    feasibility = {
        "recommended_method": optimizer.get("recommended_method"),
        "methods": optimizer.get("methods"),
        "feasibility_status": optimizer.get("feasibility_status"),
        "mathematical_feasibility": optimizer.get("mathematical_feasibility"),
        "economic_eligibility": optimizer.get("economic_eligibility"),
        "implementation_feasibility": optimizer.get("implementation_feasibility"),
        "recommendation_eligibility": optimizer.get("recommendation_eligibility"),
        "mandate_feasible": optimizer.get("mandate_feasible"),
        "mandate_infeasible_reasons": optimizer.get("mandate_infeasible_reasons"),
        "mandatory_constraints_satisfied": optimizer.get("mandatory_constraints_satisfied"),
        "authoritative_recommendation_eligible": optimizer.get("authoritative_recommendation_eligible"),
        "pre_solve_conflicts": optimizer.get("pre_solve_conflicts"),
    }
    constraints_summary = {
        "enforcement": optimizer.get("constraint_enforcement"),
        "mandatory_constraints_satisfied": optimizer.get("mandatory_constraints_satisfied"),
        "unsatisfied_mandatory_constraints": optimizer.get("unsatisfied_mandatory_constraints"),
        "note": (
            "Each constraint has an explicit status: enforced, partially_enforced, unsupported or not_applicable. Unsupported mandatory constraints prevent authoritative recommendation publication."
        ),
    }
    transaction_summary = report.get("rebalance") or {}
    trades_payload = transaction_summary.get("trades") if isinstance(transaction_summary.get("trades"), dict) else {}
    trade_list = list(trades_payload.get("trades") or [])
    known_cost_total = 0.0
    for trade in trade_list:
        cost = trade.get("cost") if isinstance(trade.get("cost"), dict) else {}
        value = cost.get("total_base") if cost.get("total_base") is not None else cost.get("total")
        known_cost_total += float(value or 0.0)
    recommendation_summary = {
        "selection": recommendation.get("selection"),
        "status": recommendation.get("status"),
        "reason_code": recommendation.get("reason_code"),
        "reason": recommendation.get("reason"),
        "candidates": recommendation.get("candidates"),
        "rejections": recommendation.get("rejections"),
        "mandate_feasible": optimizer.get("mandate_feasible"),
        "authoritative_recommendation_eligible": optimizer.get("authoritative_recommendation_eligible"),
        "expected_return_provenance": provenance.get("expected_return_provenance") if isinstance(provenance, dict) else None,
    }
    summary = report.get("summary") or {}
    denominators = research.get("coverage_denominators") or {}
    exec_summary = execution.get("summary") or {}
    coverage_overview = {
        "issuers_assessed": research.get("issuers"),
        "research_plan_issuers": (plan.get("summary") or {}).get("unique_issuers"),
        "research_available": exec_summary.get("succeeded"),
        "research_deferred": (exec_summary.get("deferred_offline") or 0) + (exec_summary.get("deferred_budget") or 0),
        "denominators": {k: (v.get("nav") if isinstance(v, dict) else v) for k, v in denominators.items()} if isinstance(denominators, dict) else denominators,
        "root_cause_count": len([row for row in (research.get("missing_coverage_root_causes") or []) if isinstance(row, dict) and row.get("issuers")]),
    }
    report["integrated"] = {
        "schema": INTEGRATED_SCHEMA,
        "status": report["status"],
        "sections": [{"id": idx, "title": title} for idx, title in REPORT_SECTIONS],
        "executive_summary": {
            **{
                k: summary.get(k)
                for k in (
                    "nav",
                    "available_cash",
                    "restricted_or_locked_value",
                    "research_eligible_nav",
                    "recommended_method",
                    "counterfactual_selection",
                    "counterfactual_status",
                    "counterfactual_reason_code",
                    "mandate_feasible",
                    "feasibility_status",
                    "mandatory_constraints_satisfied",
                    "authoritative_recommendation_eligible",
                )
            },
            "coverage": coverage_overview,
            "research_plan_cost_estimate_eur": (plan.get("summary") or {}).get("estimated_expenditure_eur"),
            "research_execution_status": execution.get("status"),
            "next_actions": _next_actions(report, execution, stress_summary),
        },
        "inputs_and_provenance": provenance,
        "accounting_and_nav": {
            "nav": summary.get("nav"),
            "available_cash": summary.get("available_cash"),
            "restricted_or_locked_value": summary.get("restricted_or_locked_value"),
            "broker_totals": portfolio.get("broker_totals"),
            "accounting": computed.get("accounting"),
            "tax": report.get("tax"),
        },
        "data_quality": {
            "disclosures": report.get("disclosures"),
            "eligibility": report.get("eligibility"),
            "computed_data_quality": {
                "status": (computed.get("data_quality") or {}).get("status"),
                "errors": (computed.get("data_quality") or {}).get("errors") or [],
                "warnings": (computed.get("data_quality") or {}).get("warnings") or [],
            },
        },
        "research": research_summary,
        "coverage": research_coverage,
        "company_findings": _company_findings(assessments, report.get("decisions")),
        "economic_exposure": economic_summary,
        "strategic_groups": {
            "strategic": strategic_summary,
            "concentration": construction.get("concentration"),
            "asset_class_targets": construction.get("asset_class_targets"),
        },
        "fundamental_scenarios": {
            "note": (
                "Fundamental downside/central/upside scenarios and convergence cases come from the "
                "same company research expected-return engine; they are conditional on available "
                "distributions and evidence."
            ),
            "security_assessments": [
                {
                    "issuer_id": a.get("issuer_id"),
                    "ticker": a.get("ticker"),
                    "expected_return_bounded": a.get("expected_return_bounded"),
                    "eligibility": a.get("eligibility"),
                }
                for a in assessments
            ],
        },
        "valuation": _valuation_summary(assessments),
        "expected_returns": _expected_return_summary(assessments, report.get("research", {}).get("expected_return_provenance")),
        "risk": risk_summary,
        "stress": stress_summary,
        "strategic_allocation": strategic_summary,
        "feasibility": feasibility,
        "constraints": constraints_summary,
        "recommended_portfolio": {
            "current_weights": optimizer.get("current_weights") or construction.get("current_weights"),
            "target_weights": (report.get("rebalance") or {}).get("targets"),
            "recommended_method": optimizer.get("recommended_method"),
            "note": "Security target weights are fractions of NAV consistent with the selected alternative and constraints; implementation is simulated only.",
        },
        "transactions": {
            "status": trades_payload.get("status") or transaction_summary.get("status"),
            "trades": trade_list,
            "sells": list(trades_payload.get("sells") or []),
            "funded_buys": list(trades_payload.get("funded_buys") or []),
            "unfunded_buys": list(trades_payload.get("unfunded_buys") or []),
            "rejected": list(trades_payload.get("rejected") or []),
            "restricted_or_unsellable": list(trades_payload.get("restricted_or_unsellable") or []),
            "cash": trades_payload.get("cash") or transaction_summary.get("cash"),
            "costs": {
                "total_base": known_cost_total,
                "trade_count": len(trade_list),
                "per_trade": [
                    {"symbol": t.get("symbol"), "side": t.get("side"), "cost_base": ((t.get("cost") or {}).get("total_base") if isinstance(t.get("cost"), dict) else None)} for t in trade_list
                ],
            },
            "tax": transaction_summary.get("tax") or trades_payload.get("tax"),
            "warnings": trades_payload.get("warnings") or transaction_summary.get("warnings"),
        },
        "counterfactuals": counterfactuals,
        "recommendation": recommendation_summary,
        "limitations": _limitations(report, execution, stress_summary),
        "reproducibility": {
            "schema_version": INTEGRATED_SCHEMA,
            "generated_at_utc": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "as_of": report.get("as_of"),
            "base_currency": report.get("base_currency"),
            "research_depth": depth_mode,
            "estimate_only": bool(estimate_only),
            "offline": bool(offline),
            "budget_eur": round(float(budget_eur or 0.0), 6),
            "research_budget_eur": research_cap,
            "budget_spent_estimate_eur": round(estimated_spend, 6),
            "covariance_fingerprint": construction.get("covariance_fingerprint"),
            "correlation_fingerprint": construction.get("stress_fingerprint") or construction.get("correlation_fingerprint"),
            "selective_invalidation": invalidation_plan,
            "analysis_cache_reuse": (provenance or {}).get("research_cache_reused"),
            "artifacts_are_private": True,
            "note": "The same report object is rendered to JSON, Markdown and Excel; values agree across formats. Reproducibility preserves caches and provenance instead of deleting shared data.",
        },
    }
    # Ensure the report references itself consistently for sections that read top-level fields.
    report["selective_invalidation"] = invalidation_plan
    return report


def _next_actions(report: dict, execution: dict, stress_summary: dict) -> list[str]:
    actions = []
    recommendation = (report.get("counterfactuals") or {}).get("recommendation") or {}
    if recommendation.get("selection") == "do_nothing" and recommendation.get("reason_code") == "insufficient_company_specific_research":
        actions.append("Complete company-specific research for material unresolved holdings before revising portfolio weights.")
    if execution.get("remaining_priorities") or []:
        actions.append("Resume deferred research in priority order within the remaining budget cap.")
    if (report.get("disclosures") or {}).get("stale_prices"):
        actions.append("Refresh stale prices/sessions before executing any transaction.")
    if (report.get("disclosures") or {}).get("restricted_assets"):
        actions.append("Confirm restricted/locked asset treatment with the broker and tax advisor.")
    if stress_summary.get("status") == "unavailable":
        actions.append("Supply market data to enable covariance-based risk and shared-factor stress testing.")
    if not actions:
        actions.append("Review material limitations and execute only after manual confirmation; nothing is placed automatically.")
    return actions


# ---------------------------------------------------------------------------
# Rendering (Markdown / text / Excel) — all derived from the same report object
# ---------------------------------------------------------------------------


def _cell(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.4f}"
    if isinstance(value, dict):
        return ", ".join(f"{k}={v}" for k, v in list(value.items())[:6])
    if isinstance(value, (list, tuple)):
        return f"{len(value)} item(s)"
    return str(value)


def _table(headers: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(str(h) for h in headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in rows:
        out.append("| " + " | ".join(_cell(value).replace("|", "/") for value in row) + " |")
    return out


def _pct(value):
    number = _num(value)
    return "n/a" if number is None else f"{number:.2%}"


def _nav(value):
    number = _num(value)
    return "n/a" if number is None else f"{number:,.2f}"


def render_integrated_markdown(report: dict) -> str:
    """Render the 22-section integrated report as Markdown from the canonical report object."""
    integrated = report.get("integrated") or {}
    summary = integrated.get("executive_summary") or {}
    research = integrated.get("research") or {}
    plan = research.get("plan") or {}
    execution = research.get("execution") or {}
    coverage = integrated.get("coverage") or {}
    lines = [
        f"# Integrated portfolio analysis — {report.get('portfolio_id') or 'default'}",
        "",
        f"- As of: **{report.get('as_of')}** | Base currency: **{report.get('base_currency')}** | Status: **{report.get('status')}**",
        f"- NAV: **{_nav(summary.get('nav'))}** | Available cash: **{_nav(summary.get('available_cash'))}** | Restricted/locked: **{_nav(summary.get('restricted_or_locked_value'))}**",
        f"- Counterfactual selection: **{summary.get('counterfactual_selection')}** ({summary.get('counterfactual_status')}; {summary.get('counterfactual_reason_code')})",
        (
            f"- Mandate feasible: **{summary.get('mandate_feasible')}** | Feasibility: **{summary.get('feasibility_status')}** | "
            f"Authoritative recommendation eligible: **{summary.get('authoritative_recommendation_eligible')}**"
        ),
        "",
    ]

    # 1 Executive summary
    lines += ["## 1. Executive summary", ""]
    rec = integrated.get("recommendation") or {}
    lines.append(f"Recommendation: **{rec.get('selection')}** — {rec.get('status')} ({rec.get('reason_code')}). {rec.get('reason') or ''}")
    lines.append("")
    cov = summary.get("coverage") or {}
    lines += _table(["Coverage metric", "Value"], [[k, v] for k, v in cov.items() if k != "denominators"])
    lines.append("")
    lines += [f"- {action}" for action in (summary.get("next_actions") or [])]

    # 2 Inputs & provenance
    prov = integrated.get("inputs_and_provenance") or {}
    lines += ["", "## 2. Inputs and provenance", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Portfolio id", prov.get("portfolio_id")],
            ["As of", prov.get("as_of")],
            ["Base currency", prov.get("base_currency")],
            ["Broker accounts", prov.get("broker_accounts")],
            ["FX rates present", prov.get("fx_rates_present")],
            ["Corporate actions", prov.get("corporate_actions")],
            ["Research cache reuse", prov.get("research_cache_reused")],
            ["Analysis schema status", prov.get("analysis_schema_status")],
            ["Research plan estimated cost (EUR)", prov.get("research_plan_estimated_cost_eur")],
        ],
    )
    lines += ["", f"Position price provenance: {_cell(prov.get('position_prices'))}."]

    # 3 Accounting & NAV
    accounting = integrated.get("accounting_and_nav") or {}
    lines += ["", "## 3. Accounting and NAV reconciliation", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["NAV", _nav(accounting.get("nav"))],
            ["Available cash", _nav(accounting.get("available_cash"))],
            ["Restricted/locked value", _nav(accounting.get("restricted_or_locked_value"))],
            ["Broker totals", accounting.get("broker_totals")],
            ["Tax rules", accounting.get("tax")],
        ],
    )

    # 4 Data quality
    lines += ["", "## 4. Data quality and disclosures", ""]
    disclosures = (integrated.get("data_quality") or {}).get("disclosures") or {}
    for key in ("stale_broker_sessions", "stale_prices", "transaction_history", "tax_lot_coverage", "restricted_assets", "cash_by_account"):
        lines.append(f"- **{key}**: {_cell(disclosures.get(key))}")
    if disclosures.get("note"):
        lines.append(f"- {disclosures['note']}")

    # 5 Research plan & acquisition
    lines += ["", "## 5. Research plan and automatic acquisition", ""]
    lines += _table(
        ["Plan metric", "Value"],
        [
            ["Mode", plan.get("mode") or plan.get("research_depth")],
            ["Estimated provider requests", (plan.get("summary") or {}).get("estimated_provider_requests")],
            ["Estimated AI calls", (plan.get("summary") or {}).get("estimated_ai_calls")],
            ["Estimated cost (EUR)", (plan.get("summary") or {}).get("estimated_expenditure_eur")],
            ["Budget (EUR)", plan.get("budget_eur")],
            ["Issuers", (plan.get("summary") or {}).get("unique_issuers")],
            ["Execution status", execution.get("status")],
            ["Execution summary", execution.get("summary")],
            ["Remaining priorities", execution.get("remaining_priorities")],
        ],
    )
    priorities = (plan.get("issuers") or [])[:10]
    if priorities:
        lines += ["", "Top research priorities:"]
        lines += _table(
            ["Rank", "Issuer", "Planned depth", "Cache status", "Priority score", "Reason"],
            [
                [row.get("priority_rank"), row.get("issuer_id") or row.get("ticker"), row.get("planned_depth"), row.get("cache_status"), row.get("priority_score"), row.get("priority_reason")]
                for row in priorities
            ],
        )

    # 6 Coverage funnel
    lines += ["", "## 6. Coverage funnel and missing-evidence root causes", ""]
    lines += _table(
        ["Denominator", "NAV"],
        [[k, _nav(v)] for k, v in ((coverage.get("denominators") or {}).items())],
    )
    funnel = coverage.get("funnel") or {}
    lines.append("")
    lines += _table(
        ["Funnel stage", "By issuer/NAV"],
        [[stage, (funnel.get("stages") or {}).get(stage)] for stage in (funnel.get("order") or [])],
    )
    root_causes = [row for row in (coverage.get("root_causes") or []) if isinstance(row, dict) and row.get("issuers")]
    if root_causes:
        lines += ["", "Missing-coverage root causes (primary, one per unresolved holding):"]
        lines += _table(
            ["Category", "Issuers", "NAV fraction", "Publishable valuation", "Expected return", "Allocation", "Purchase"],
            [
                [
                    row.get("category"),
                    row.get("issuers"),
                    row.get("nav_fraction"),
                    ((row.get("impact") or {}).get("publishable_valuation") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("expected_return") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("allocation_eligibility") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("purchase_eligibility") or {}).get("issuers"),
                ]
                for row in root_causes
            ],
        )
    readiness = coverage.get("capability_readiness") or {}
    if readiness:
        lines += ["", "Capability readiness:"]
        lines += _table(["Capability", "Status", "Reasons"], [[k, (v or {}).get("status"), (v or {}).get("reasons")] for k, v in readiness.items()])

    # 7 Company findings
    findings = integrated.get("company_findings") or {}
    lines += ["", "## 7. Company findings", ""]
    lines += _table(
        ["Category", "Issuers", "Available/partial", "Notes surfaced"],
        [[key, row.get("issuers"), row.get("available_or_partial"), row.get("notable")] for key, row in (findings.get("categories") or {}).items()],
    )
    for row in (findings.get("per_issuer") or [])[:40]:
        lines.append(
            f"- **{row.get('issuer_id')}** — classification: {row.get('classification') or 'n/a'}; basis: {row.get('expected_return_basis') or 'n/a'}; "
            f"company-specific: {row.get('expected_return_company_specific')}; red flags: {row.get('red_flags_state') or 'n/a'}; reason: {row.get('reason') or 'n/a'}"
        )

    # 8 Economic exposure & stress
    econ = integrated.get("economic_exposure") or {}
    factors = econ.get("factors") or {}
    stress = integrated.get("stress") or {}
    lines += ["", "## 8. Economic exposure and dependency graph", ""]
    factor_rows = factors.get("factor_exposure_rows") or []
    if factor_rows:
        lines += _table(
            ["Factor", "Exposure base", "Exposure % NAV", "Unresolved risk", "Shared"],
            [
                [row.get("factor_id"), row.get("allocated_exposure_base"), row.get("allocated_exposure_pct_nav"), row.get("unresolved_risk"), len(row.get("positions") or []) > 1]
                for row in factor_rows[:20]
            ],
        )
    else:
        lines.append(f"Factor exposure: {_cell(factors.get('status'))} — {factors.get('reason') or 'see provenance'}")

    # 14 Stress is rendered here in sequence later; 9-13 next.
    # 9 Strategic groups
    lines += ["", "## 9. Industry and strategic groups", ""]
    groups = integrated.get("strategic_groups") or {}
    lines += _table(
        ["Item", "Value"],
        [
            ["Asset class targets", groups.get("asset_class_targets")],
            ["Concentration", groups.get("concentration")],
            ["Strategic mode", (groups.get("strategic") or {}).get("mode")],
        ],
    )

    # 10 Fundamental scenarios
    lines += ["", "## 10. Fundamental scenarios", ""]
    lines.append((integrated.get("fundamental_scenarios") or {}).get("note") or "No fundamental scenarios available.")
    scenarios_rows = [
        [
            a.get("issuer_id"),
            a.get("ticker"),
            (a.get("expected_return_bounded") or {}).get("downside"),
            (a.get("expected_return_bounded") or {}).get("expected_return"),
            (a.get("expected_return_bounded") or {}).get("upside"),
            (a.get("expected_return_bounded") or {}).get("confidence"),
        ]
        for a in ((integrated.get("fundamental_scenarios") or {}).get("security_assessments") or [])
    ]
    if scenarios_rows:
        lines += _table(["Issuer", "Ticker", "Downside", "Central", "Upside", "Confidence"], scenarios_rows)

    # 11 Valuation ranges
    valuation = integrated.get("valuation") or {}
    lines += ["", "## 11. Valuation ranges", ""]
    lines += _table(
        ["Issuer", "Ticker", "Value/share", "Price", "Upside", "Confidence", "Dispersion", "Publishable", "Withheld", "Missing"],
        [
            [
                row.get("issuer_id"),
                row.get("ticker"),
                row.get("base_value_per_share"),
                row.get("market_price"),
                row.get("upside_to_base"),
                (row.get("uncertainty") or {}).get("confidence_label"),
                (row.get("uncertainty") or {}).get("method_dispersion"),
                row.get("expected_return_publishable"),
                row.get("valuation_withheld"),
                row.get("missing_information"),
            ]
            for row in (valuation.get("rows") or [])
        ],
    )

    # 12 Expected returns
    er = integrated.get("expected_returns") or {}
    lines += ["", "## 12. Expected returns", ""]
    lines += _table(
        ["Issuer", "Ticker", "Annual", "Downside", "Upside", "Basis", "Conditional", "Company-specific", "Horizon", "Confidence"],
        [
            [
                row.get("issuer_id"),
                row.get("ticker"),
                row.get("expected_return_annual"),
                row.get("downside"),
                row.get("upside"),
                row.get("canonical_return_basis") or row.get("return_basis"),
                row.get("total_return_conditional"),
                row.get("company_specific"),
                row.get("horizon_years"),
                row.get("confidence"),
            ]
            for row in (er.get("rows") or [])
        ],
    )
    provenance = er.get("provenance") or {}
    if provenance:
        lines += ["", f"Provenance: {_cell(provenance)}"]

    # 13 Risk & covariance
    risk = integrated.get("risk") or {}
    lines += ["", "## 13. Risk and covariance", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Covariance", risk.get("covariance")],
            ["Covariance fingerprint", risk.get("covariance_fingerprint")],
            ["Stress correlation floor", risk.get("stress_correlation")],
            ["Notes", risk.get("optimizer_covariance_notes")],
        ],
    )

    # 14 Integrated stress
    lines += ["", "## 14. Integrated stress testing", ""]
    stress_rows = stress.get("scenarios") or {}
    if stress_rows:
        lines += _table(
            ["Scenario", "Loss base", "Loss % NAV", "Applicable", "Shared factor", "Unresolved % NAV", "Factor shocks"],
            [
                [
                    row.get("label") or name,
                    row.get("loss_base"),
                    row.get("loss_pct_nav"),
                    row.get("applicable"),
                    row.get("shared_factor_scenario"),
                    row.get("unresolved_exposure_pct_nav"),
                    row.get("factor_shocks"),
                ]
                for name, row in stress_rows.items()
            ],
        )
        shared = stress.get("shared_factor_scenarios") or {}
        lines += ["", f"Shared-factor scenarios: {', '.join(shared.keys()) if shared else 'none'}. Worst scenario: {(stress.get('worst_scenario') or {}).get('label') or 'n/a'}."]
    else:
        lines.append(f"Stress testing {stress.get('status')}: {stress.get('reason') or 'see provenance'}")

    # 15 Strategic allocation
    strategic = integrated.get("strategic_allocation") or {}
    lines += ["", "## 15. Strategic allocation", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Mode", strategic.get("mode")],
            ["Semantic", strategic.get("integration_semantic")],
            ["Equity target", strategic.get("equity_target")],
            ["Equity band", strategic.get("equity_band")],
            ["Hard mandate", strategic.get("hard_mandate")],
            ["Gaps", strategic.get("gaps") or strategic.get("implementation_gaps")],
            ["Scope note", strategic.get("whole_portfolio_vs_sleeve")],
        ],
    )

    # 16 Feasibility & optimization
    feasibility = integrated.get("feasibility") or {}
    lines += ["", "## 16. Feasibility and optimization methods", ""]
    lines += _table(
        ["Item", "Value"],
        [
            [key, feasibility.get(key)]
            for key in (
                "feasibility_status",
                "mathematical_feasibility",
                "economic_eligibility",
                "implementation_feasibility",
                "recommendation_eligibility",
                "mandate_feasible",
                "mandate_infeasible_reasons",
                "mandatory_constraints_satisfied",
                "authoritative_recommendation_eligible",
                "pre_solve_conflicts",
            )
        ],
    )
    method_rows = ((feasibility.get("methods") or {}).items()) if isinstance(feasibility.get("methods"), dict) else []
    if method_rows:
        lines += [""]
        lines += _table(
            ["Method", "Expected return", "Volatility", "Turnover", "Cash", "Feasible", "Authoritative"],
            [
                [
                    name,
                    m.get("expected_return"),
                    m.get("volatility"),
                    m.get("turnover_vs_current"),
                    m.get("cash_weight"),
                    m.get("feasible") if m.get("feasible") is not None else m.get("feasibility_status"),
                    m.get("authoritative_recommendation_eligible"),
                ]
                for name, m in method_rows
            ],
        )

    # 17 Constraints
    constraints = integrated.get("constraints") or {}
    lines += ["", "## 17. Constraint enforcement statuses", ""]
    enforcement = constraints.get("enforcement") or {}
    if enforcement:
        lines += _table(
            ["Constraint", "Status", "Mandatory", "Mechanism", "Reason", "Evidence"],
            [[key, row.get("status"), row.get("mandatory"), row.get("mechanism"), row.get("reason"), row.get("evidence")] for key, row in enforcement.items()],
        )
    lines.append("")
    lines.append(constraints.get("note") or "")

    # 18 Recommended portfolio
    portfolio_block = integrated.get("recommended_portfolio") or {}
    lines += ["", "## 18. Recommended portfolio and security weights", ""]
    targets = portfolio_block.get("target_weights") or []
    if targets:
        lines += _table(
            ["Symbol", "Current weight", "Target weight", "Delta value"],
            [[t.get("symbol") or t.get("asset_id"), t.get("current_weight"), t.get("target_weight"), t.get("delta_value_base")] for t in targets[:80]],
        )
    else:
        lines.append("No target weight vector produced (current portfolio retained).")

    # 19 Transactions
    transactions = integrated.get("transactions") or {}
    lines += ["", "## 19. Transactions, costs, funding and tax lots", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Status", transactions.get("status")],
            ["Trades", transactions.get("trades")],
            ["Sells", transactions.get("sells")],
            ["Funded buys", transactions.get("funded_buys")],
            ["Unfunded buys", transactions.get("unfunded_buys")],
            ["Rejected", transactions.get("rejected")],
            ["Restricted/unsellable", transactions.get("restricted_or_unsellable")],
            ["Cash", transactions.get("cash")],
            ["Costs", transactions.get("costs")],
            ["Tax", transactions.get("tax")],
            ["Warnings", transactions.get("warnings")],
        ],
    )

    # 20 Counterfactuals
    cf = integrated.get("counterfactuals") or {}
    lines += ["", "## 20. Counterfactuals and alternatives", ""]
    cf_rec = cf.get("recommendation") or {}
    lines.append(f"Selection **{cf_rec.get('selection')}** — status **{cf_rec.get('status')}**, reason code **{cf_rec.get('reason_code')}**. {cf_rec.get('reason') or ''}")
    lines.append("")
    candidates = cf_rec.get("candidates") or {}
    if candidates:
        lines += _table(
            ["Alternative", "Available", "Feasible", "Expected return", "Volatility", "Turnover", "Turnover cost", "Reason"],
            [
                [
                    name,
                    c.get("available"),
                    c.get("feasible"),
                    c.get("expected_annual_return"),
                    c.get("volatility"),
                    c.get("turnover"),
                    c.get("turnover_cost_fraction"),
                    c.get("available_reason") or c.get("rejection_reason") or c.get("status"),
                ]
                for name, c in candidates.items()
            ],
        )
    rejections = cf_rec.get("rejections") or {}
    if rejections:
        lines += ["", "Rejections: " + "; ".join(f"{k}: {v}" for k, v in rejections.items())]

    # 21 Recommendation & limitations
    lines += ["", "## 21. Final recommendation, limitations and matters requiring review", ""]
    lines.append(f"- Selection: **{rec.get('selection')}** ({rec.get('status')}; {rec.get('reason_code')})")
    lines.append(f"- {rec.get('reason') or ''}")
    for item in integrated.get("limitations") or []:
        lines.append(f"- Limitation: {item}")

    # 22 Reproducibility
    repro = integrated.get("reproducibility") or {}
    lines += ["", "## 22. Reproducibility and provenance", ""]
    lines += _table(
        ["Item", "Value"],
        [
            ["Schema", repro.get("schema_version")],
            ["Generated at", repro.get("generated_at_utc")],
            ["As of", repro.get("as_of")],
            ["Research depth", repro.get("research_depth")],
            ["Estimate only", repro.get("estimate_only")],
            ["Offline", repro.get("offline")],
            ["Budget (EUR)", repro.get("budget_eur")],
            ["Research budget (EUR)", repro.get("research_budget_eur")],
            ["Estimated spend (EUR)", repro.get("budget_spent_estimate_eur")],
            ["Covariance fingerprint", repro.get("covariance_fingerprint")],
            ["Correlation fingerprint", repro.get("correlation_fingerprint")],
            ["Cache reuse", repro.get("analysis_cache_reuse")],
        ],
    )
    lines.append("")
    lines.append(repro.get("note") or "")
    return "\n".join(lines).rstrip() + "\n"


def render_integrated_text(report: dict) -> str:
    """Console-friendly text: the same Markdown structure without relying on an external renderer."""
    return render_integrated_markdown(report)


def _integrated_sheets(report: dict) -> list[dict]:
    integrated = report.get("integrated") or {}
    summary = integrated.get("executive_summary") or {}
    sheets = [
        {
            "name": "Executive Summary",
            "rows": [["Metric", "Value"]]
            + [[key, value] for key, value in summary.items() if key not in {"coverage", "next_actions"}]
            + [["Coverage", summary.get("coverage")]]
            + [["Next actions", summary.get("next_actions")]],
        },
        {
            "name": "Research Plan",
            "rows": [["Rank", "Issuer", "Depth", "Cache status", "Priority score", "Estimated cost EUR", "Reason"]]
            + [
                [
                    row.get("priority_rank"),
                    row.get("issuer_id") or row.get("ticker"),
                    row.get("planned_depth"),
                    row.get("cache_status"),
                    row.get("priority_score"),
                    (row.get("estimated") or {}).get("cost_eur"),
                    row.get("priority_reason"),
                ]
                for row in ((integrated.get("research") or {}).get("plan", {}).get("issuers") or [])
            ],
        },
        {
            "name": "Coverage Root Causes",
            "rows": [["Category", "Issuers", "NAV fraction", "Valuation impact", "Expected return impact", "Allocation impact", "Purchase impact"]]
            + [
                [
                    row.get("category"),
                    row.get("issuers"),
                    row.get("nav_fraction"),
                    ((row.get("impact") or {}).get("publishable_valuation") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("expected_return") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("allocation_eligibility") or {}).get("issuers"),
                    ((row.get("impact") or {}).get("purchase_eligibility") or {}).get("issuers"),
                ]
                for row in ((integrated.get("coverage") or {}).get("root_causes") or [])
                if isinstance(row, dict)
            ],
        },
        {
            "name": "Expected Returns",
            "rows": [["Issuer", "Ticker", "Annual", "Downside", "Upside", "Basis", "Company specific", "Confidence"]]
            + [
                [
                    row.get("issuer_id"),
                    row.get("ticker"),
                    row.get("expected_return_annual"),
                    row.get("downside"),
                    row.get("upside"),
                    row.get("canonical_return_basis"),
                    row.get("company_specific"),
                    row.get("confidence"),
                ]
                for row in ((integrated.get("expected_returns") or {}).get("rows") or [])
            ],
        },
        {
            "name": "Risk and Stress",
            "rows": [["Scenario", "Loss base", "Loss % NAV", "Shared factor", "Unresolved % NAV"]]
            + [
                [row.get("label") or name, row.get("loss_base"), row.get("loss_pct_nav"), row.get("shared_factor_scenario"), row.get("unresolved_exposure_pct_nav")]
                for name, row in ((integrated.get("stress") or {}).get("scenarios") or {}).items()
            ],
        },
        {
            "name": "Allocation",
            "rows": [["Symbol", "Current weight", "Target weight", "Delta value"]]
            + [
                [t.get("symbol") or t.get("asset_id"), t.get("current_weight"), t.get("target_weight"), t.get("delta_value_base")]
                for t in ((integrated.get("recommended_portfolio") or {}).get("target_weights") or [])
            ],
        },
        {
            "name": "Constraints",
            "rows": [["Constraint", "Status", "Mandatory", "Mechanism", "Reason"]]
            + [[key, row.get("status"), row.get("mandatory"), row.get("mechanism"), row.get("reason")] for key, row in (((integrated.get("constraints") or {}).get("enforcement") or {}).items())],
        },
        {
            "name": "Counterfactuals",
            "rows": [["Alternative", "Available", "Feasible", "Expected return", "Volatility", "Turnover", "Reason"]]
            + [
                [name, c.get("available"), c.get("feasible"), c.get("expected_annual_return"), c.get("volatility"), c.get("turnover"), c.get("available_reason") or c.get("rejection_reason")]
                for name, c in (((integrated.get("counterfactuals") or {}).get("recommendation") or {}).get("candidates") or {}).items()
            ],
        },
        {
            "name": "Provenance",
            "rows": [["Item", "Value"]] + [[key, value] for key, value in ((integrated.get("reproducibility") or {}).items()) if key != "selective_invalidation"],
        },
    ]
    return sheets


def export_integrated_report(report: dict, path: str | Path, output_format: str | None = None) -> Path:
    """Write the integrated report to an explicit path in the chosen format."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fmt = str(output_format or target.suffix.lstrip(".") or "json").casefold()
    if fmt == "json":
        target.write_text(report_to_json(report), encoding="utf-8")
    elif fmt in {"md", "markdown"}:
        target.write_text(render_integrated_markdown(report), encoding="utf-8")
    elif fmt in {"xlsx", "excel"}:
        write_xlsx(_integrated_sheets(report), target)
    elif fmt in {"text", "txt"}:
        target.write_text(render_integrated_text(report), encoding="utf-8")
    else:
        raise ValueError(f"unknown output format: {output_format}")
    return target


def write_integrated_reports(report: dict, *, out_dir: str | Path = ".cache/rebuild/portfolio", formats: tuple[str, ...] = ("json", "md", "xlsx")) -> dict[str, str]:
    """Write the private integrated report in JSON, Markdown and Excel (same report object)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = "portfolio-analyze"
    paths: dict[str, str] = {}
    for output_format in formats:
        if output_format == "json":
            path = out / f"{base}.json"
            path.write_text(report_to_json(report), encoding="utf-8")
        elif output_format in {"md", "markdown"}:
            path = out / f"{base}.md"
            path.write_text(render_integrated_markdown(report), encoding="utf-8")
        elif output_format in {"xlsx", "excel"}:
            path = out / f"{base}.xlsx"
            write_xlsx(_integrated_sheets(report), path)
        elif output_format in {"text", "txt"}:
            path = out / f"{base}.txt"
            path.write_text(render_integrated_text(report), encoding="utf-8")
        else:
            raise ValueError(f"unknown format: {output_format}")
        paths[output_format] = str(path)
    return paths


__all__ = [
    "DEFAULT_SCENARIOS",
    "INTEGRATED_SCHEMA",
    "REPORT_SECTIONS",
    "build_integrated_analysis",
    "export_integrated_report",
    "render_integrated_markdown",
    "render_integrated_text",
    "write_integrated_reports",
]
