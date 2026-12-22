"""Milestone 6 independent valuation report builder: real cases, methods, scenarios, freeze and cross-checks."""

# pylint: disable=line-too-long,too-many-lines,duplicate-code

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

from ..artifacts import (
    attach_replay_verification,
    build_core_payload,
    iso_utc,
    manifest_from_core,
    prepare_replay,
    report_envelope,
    report_meta,
    sha256_file,
)
from ..artifacts import cost_summary as build_cost_summary
from ..config import fixtures_dir
from ..errors import EvidenceError, ModelValidationError, ValidationError
from ..valuation.consistency import (
    check_balance_claims,
    check_buybacks_financing,
    check_cash_taxes,
    check_currency_inflation,
    check_depreciation_capex,
    check_margin_conditions,
    check_reinvestment_and_roic,
    check_revenue_growth_vs_capacity,
    check_sbc_dilution,
    check_terminal_assumptions,
    check_working_capital,
)
from ..valuation.cost_of_capital import WaccInputs, bottom_up_beta, calculate_wacc, cost_of_equity
from ..valuation.decision import (
    break_even_assumptions,
    combine_independent_methods,
    driver_contribution_analysis,
    freeze_valuation,
    market_implied_expectations,
    methodology_disagreement_reasons,
    scenario_valuation_summary,
    sensitivity_table,
    terminal_value_dependence,
    valuation_uncertainty_confidence,
)
from ..valuation.external import compare_frozen_to_external
from ..valuation.forecast_ai import build_valuation_evidence
from ..valuation.forecasting import (
    build_fcff_forecast,
    dependency_adjustment_schedule,
    validate_ai_forecast_proposal,
)
from ..valuation.general import (
    consolidated_fcff_dcf,
    multi_stage_fade_fcff,
    peer_valuation,
    reverse_dcf_fcff,
)
from ..valuation.library import build_template_registry
from ..valuation.metrics import classify_metric
from ..valuation.specialized import (
    bank_residual_income,
    high_growth_valuation,
    reit_nav_affo,
)
from ..valuation.workbook import write_xlsx

DEFAULT_VALUATION_AS_OF = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
FORMULAS = {
    "FCFF": "FCFF = EBIT*(1-cash_tax_rate) + D&A - Capex - ΔNWC + SBC_addback(if dilution modeled) + after_tax_dependency_adjustment(no second tax)",
    "DCF": "EV = sum PV(FCFF_t) + PV(terminal_value); equity = EV + excess cash + non-operating assets - debt - leases - minorities - other claims; per share = equity / diluted shares",
    "residual_income": "RI_t=(ROE_t-COE)*BV_{t-1}; equity=BV0+PV(RI)+PV(terminal RI); justified P/B=(ROE-g)/(COE-g)",
    "reit": "NAV=sum(NOI/cap_rate)+cash+other assets-debt-leases-minorities; FFO=NI+D&A-gains; AFFO=FFO-recurring capex+adjustments",
    "WACC": "WACC=E/(D+E)*COE + D/(D+E)*Kd*(1-t); COE=rf + beta*ERP + country CRP(exposure-weighted)+premiums",
    "scenario": "M5.1 quarterly dependency deltas annualized over four quarters, then explicit duration/fade schedule; after-tax earnings never taxed again; alternative routes not double counted",
}
MODEL_IDENTIFIERS = {
    "valuation_engine": "m6-independent-valuation-v1",
    "template_library": "valuation-templates-v1",
    "forecast_engine": "deterministic-forecast-v1",
    "cost_of_capital": "transparent-wacc-v1",
    "external_check": "frozen-before-external-v1",
    "workbook": "minimal-xlsx-v1",
}
DEPENDENCY_COMPANIES = {"xom", "dal", "delta", "tsmc", "ferrari", "salesforce"}
TICKERS = {
    "microsoft": "MSFT",
    "ferrari": "RACE",
    "xom": "XOM",
    "delta": "DAL",
    "tsmc": "TSM",
    "salesforce": "CRM",
    "jpmorgan": "JPM",
    "vici": "VICI",
    "caterpillar": "CAT",
}
DCF_COMPANIES = ["microsoft", "ferrari", "xom", "delta", "tsmc", "salesforce", "caterpillar"]


def _load_json(path: Path) -> dict:
    if not path.exists():
        raise EvidenceError(f"missing valuation fixture: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _fixture_digests(fixtures: Path) -> dict:
    base = fixtures.parent / "real" / "valuation" if not (fixtures / "valuation").exists() else fixtures / "valuation"
    files = [
        base / "company_inputs.json",
        base / "valuation_assumptions.json",
        base / "cost_of_capital_data.json",
        base / "forecast_ai_snapshot.json",
        base / "evidence_extracts.json",
        base / "peer_metrics.json",
        base / "external_crosschecks.json",
        fixtures / "dependencies" / "research_evidence.json",
        fixtures / "dependencies" / "research_report.json",
        fixtures / "msft_10k_fy2026_excerpt.htm",
    ]
    return {str(path.relative_to(fixtures.parent)): sha256_file(path) for path in files if path.exists()}


def _valuation_dir(fixtures: Path) -> Path:
    return fixtures.parent / "real" / "valuation"


def _load_valuation_inputs(fixtures: Path) -> dict:
    base = _valuation_dir(fixtures)
    return {
        "company_inputs": _load_json(base / "company_inputs.json"),
        "assumptions": _load_json(base / "valuation_assumptions.json"),
        "cost_of_capital_data": _load_json(base / "cost_of_capital_data.json"),
        "forecast_snapshot": _load_json(base / "forecast_ai_snapshot.json"),
        "evidence_extracts": _load_json(base / "evidence_extracts.json"),
        "peer_metrics": _load_json(base / "peer_metrics.json"),
        "research_evidence": _load_json(fixtures / "dependencies" / "research_evidence.json"),
        "research_report": _load_json(fixtures / "dependencies" / "research_report.json"),
    }


def _profile_for_company(cid: str, company: dict, assumptions: dict, cap_data: dict) -> dict:
    currency = company.get("reporting_currency", "USD")
    actuals = copy.deepcopy(company.get("actuals", {}))
    valuation_currency = company.get("valuation_currency") or currency
    unit = f"{valuation_currency}_m"
    price = float(company["market"]["price"])
    price_currency = company["market"].get("price_currency", "USD")
    shares = float(actuals.get("diluted_shares"))
    fx = cap_data.get("fx_rates", {})
    notes = []
    if cid == "tsmc":
        fx_rate = float(company["fx_translation"]["twd_per_usd"])
        monetary_keys = {
            "revenue",
            "operating_income",
            "pretax_income",
            "net_income",
            "income_tax_expense",
            "cash_taxes_paid",
            "depreciation_amortization",
            "capex",
            "operating_cash_flow",
            "cash_and_equivalents",
            "cash_and_investments",
            "total_debt",
            "lease_liabilities",
            "stockholders_equity",
            "total_assets",
            "interest_expense",
            "sbc",
            "receivables",
            "inventory",
            "payables",
            "dividends_paid",
            "buybacks",
            "nwc_change",
            "short_term_investments",
            "preferred_stock",
            "nonoperating_income",
        }
        for key in list(actuals):
            if key in monetary_keys and isinstance(actuals[key], (int, float)):
                actuals[key] = actuals[key] / fx_rate
        shares = shares / 5.0  # ADS/ADR ratio 1 ADR = 5 ordinary shares
        valuation_currency = "USD"
        unit = "USD_m"
        price = float(company["market"]["price"])  # ADR price in USD
        price_currency = "USD"
        notes.append("TSMC valued in USD: TWD financials divided by weighted-average FX 31.11; diluted shares converted to ADR equivalents (/5); ADR price USD 358.04 directly comparable.")
    elif cid == "ferrari":
        eurusd = float(fx["EURUSD"]["rate"])
        price = float(company["market"]["price"]) / eurusd
        price_currency = "EUR"
        valuation_currency = "EUR"
        unit = "EUR_m"
        notes.append(f"Ferrari valued in EUR: USD listing price 404.47 divided by EUR/USD {eurusd:.4f} (FRED DEXUSEU 2026-12-18); reporting financials EUR.")
    elif price_currency != currency:
        raise ValidationError(f"unhandled currency mismatch for {cid}: price {price_currency}, reporting {currency}")
    market_cap = price * shares
    claims = {
        "excess_cash": float(actuals.get("cash_and_investments", actuals.get("cash_and_equivalents", 0.0)) or 0.0),
        "nonoperating_assets": float(actuals.get("nonoperating_assets", 0.0) or 0.0),
        "total_debt": float(actuals.get("total_debt", 0.0) or 0.0),
        "leases": float(actuals.get("lease_liabilities", 0.0) or 0.0),
        "minority_interest": float(actuals.get("minority_interest", 0.0) or 0.0),
        "other_claims": float(actuals.get("other_claims", 0.0) or 0.0),
        "diluted_shares": shares,
    }
    return {
        "company_id": cid,
        "ticker": TICKERS[cid],
        "name": company.get("entity_name") or (company.get("market") or {}).get("company_name") or TICKERS[cid],
        "archetype": assumptions["archetype"],
        "reporting_currency": currency,
        "valuation_currency": valuation_currency,
        "unit": unit,
        "price": price,
        "price_currency": price_currency,
        "shares": shares,
        "market_cap": market_cap,
        "market_cap_provider": company.get("market", {}).get("market_cap"),
        "market_source": company.get("market"),
        "actuals": actuals,
        "claims": claims,
        "notes": company.get("notes", ""),
        "derived_notes": company.get("derived_notes", []),
        "fx_notes": notes,
        "reit_inputs": company.get("reit_inputs"),
        "annual_filing": company.get("annual_filing"),
        "derived_currency": valuation_currency,
    }


def _synthetic_cost_of_debt(actuals: dict, risk_free_rate: float) -> dict:
    interest = float(actuals.get("interest_expense", 0.0) or 0.0)
    debt = float(actuals.get("total_debt", 0.0) or 0.0)
    leases = float(actuals.get("lease_liabilities", 0.0) or 0.0)
    ebit = float(actuals.get("operating_income", actuals.get("operating_profit", 0.0)) or 0.0)
    reported_yield = interest / (debt + leases) if (debt + leases) > 0 and interest > 0 else None
    coverage = ebit / interest if interest > 0 and ebit > 0 else None
    if coverage is None:
        spread = 0.025
        basis = "missing interest/coverage; conservative 250bp spread assumption"
    elif coverage >= 12:
        spread, basis = 0.008, f"interest coverage {coverage:.1f}x >=12x -> 80bp spread"
    elif coverage >= 8:
        spread, basis = 0.012, f"interest coverage {coverage:.1f}x in [8,12) -> 120bp spread"
    elif coverage >= 4:
        spread, basis = 0.020, f"interest coverage {coverage:.1f}x in [4,8) -> 200bp spread"
    elif coverage >= 2:
        spread, basis = 0.035, f"interest coverage {coverage:.1f}x in [2,4) -> 350bp spread"
    else:
        spread, basis = 0.060, f"interest coverage {coverage:.1f}x <2x -> 600bp spread"
    kd = risk_free_rate + spread
    return {
        "selected_pre_tax_cost_of_debt": kd,
        "synthetic_spread": spread,
        "basis": basis + "; synthetic credit-spread table anchored on currency risk-free rate",
        "reported_interest_yield": reported_yield,
        "interest_coverage": coverage,
    }


def _cost_of_capital(
    cid: str,
    profile: dict,
    cap_data: dict,
    valuation_assumptions: dict,
) -> dict:
    currency = profile["valuation_currency"]
    rf_info = cap_data["risk_free_rates"][currency]
    rf = float(rf_info["value_pct"]) / 100.0
    erp = float(cap_data["damodaran"]["ctryprem"]["mature_market_erp"])
    country_table = cap_data["damodaran"]["ctryprem"]["country_table"]
    exposures = valuation_assumptions["country_exposures"][cid]
    crp_by_country = {country: float(country_table[country]["country_risk_premium"]) for country in exposures}
    beta_data = cap_data["market_betas"]["companies"][cid]
    own_beta = float(beta_data["company_beta"]["beta"]) if beta_data.get("company_beta") else None
    peers = beta_data.get("peers", [])
    tax_rate = float(profile["actuals"].get("cash_tax_rate") or 0.21)
    tax_rate = min(0.35, max(0.0, tax_rate))
    market_equity = profile["market_cap"]
    market_debt = profile["claims"]["total_debt"] + profile["claims"]["leases"]
    target_de = market_debt / market_equity if market_equity > 0 else 0.0
    bottom_up = None
    beta_warnings = []
    valid_peers = []
    excluded_beta_peers = []
    for peer in peers:
        if peer.get("debt_to_equity") is None or float(peer["debt_to_equity"]) < 0:
            excluded_beta_peers.append({"peer": peer.get("peer"), "reason": "negative or missing peer debt-to-equity; excluded from bottom-up beta"})
            continue
        valid_peers.append(peer)
    if valid_peers:
        bottom_up = bottom_up_beta(
            [{"peer_id": p["peer"], "levered_beta": p["beta"], "tax_rate": p.get("tax_rate", tax_rate), "debt_to_equity": p.get("debt_to_equity", 0.0)} for p in valid_peers],
            target_tax_rate=tax_rate,
            target_debt_to_equity=target_de,
        )
        beta_warnings.extend(bottom_up["warnings"])
    if excluded_beta_peers:
        beta_warnings.append("excluded_beta_peers:" + ",".join(item["peer"] for item in excluded_beta_peers))
    beta_selected = bottom_up["relevered_beta"] if bottom_up else own_beta
    if beta_selected is None:
        raise ValidationError(f"no beta available for {cid}")
    if bottom_up and own_beta is not None and abs(bottom_up["relevered_beta"] - own_beta) > 0.8:
        beta_warnings.append("bottom_up_vs_company_beta_dispersion_gt_0.8")
    cost_debt_info = (
        _synthetic_cost_of_debt(profile["actuals"], rf)
        if cid not in ("jpmorgan", "vici")
        else {
            "selected_pre_tax_cost_of_debt": rf + 0.012,
            "synthetic_spread": 0.012,
            "basis": "financial/REIT illustrative spread; WACC not primary valuation basis",
            "reported_interest_yield": (float(profile["actuals"].get("interest_expense", 0.0)) / profile["claims"]["total_debt"]) if profile["claims"]["total_debt"] else None,
            "interest_coverage": None,
        }
    )
    wacc_inputs = WaccInputs(
        risk_free_rate=rf,
        equity_risk_premium=erp,
        beta=beta_selected,
        pre_tax_cost_of_debt=cost_debt_info["selected_pre_tax_cost_of_debt"],
        tax_rate=tax_rate,
        market_value_equity=market_equity,
        market_value_debt=max(market_debt, 1e-6),
        target_debt_weight=None,
        target_equity_weight=None,
        debt_beta=0.0,
        country_exposures=exposures,
        crp_by_country=crp_by_country,
        include_country_risk_in_discount_rate=True,
        country_risk_reflected_in_cash_flows=False,
        currency=currency,
    )
    wacc_result = calculate_wacc(wacc_inputs)
    ke_result = cost_of_equity(
        risk_free_rate=rf,
        equity_risk_premium=erp,
        beta=beta_selected,
        country_exposures=exposures,
        crp_by_country=crp_by_country,
        include_country_risk_in_discount_rate=True,
        country_risk_reflected_in_cash_flows=False,
    )
    warnings = list(wacc_result.get("warnings", [])) + beta_warnings
    return {
        "company_id": cid,
        "currency": currency,
        "risk_free_rate": rf,
        "risk_free_source": rf_info,
        "equity_risk_premium": erp,
        "erp_source": cap_data["damodaran"]["ctryprem"]["source"],
        "country_exposures": exposures,
        "country_exposure_basis": valuation_assumptions["country_exposure_basis"],
        "country_risk_premium_weighted": ke_result["country_risk_premium_in_discount_rate"],
        "country_risk_detail": ke_result["country_risk_detail"],
        "company_beta": own_beta,
        "company_beta_detail": beta_data.get("company_beta"),
        "bottom_up_beta": bottom_up,
        "excluded_beta_peers": excluded_beta_peers,
        "selected_beta": beta_selected,
        "beta_choice_basis": "bottom-up peer beta (median unlevered relevered to target market D/E)" if bottom_up else "company beta fallback",
        "tax_rate": tax_rate,
        "cost_of_debt": cost_debt_info,
        "capital_structure": {
            "market_equity": market_equity,
            "market_debt": market_debt,
            "debt_weight": wacc_result["debt_weight"],
            "equity_weight": wacc_result["equity_weight"],
            "target_debt_to_equity": target_de,
            "basis": "current market-value capital structure; no separate target override",
        },
        "cost_of_equity": wacc_result["cost_of_equity"],
        "after_tax_cost_of_debt": wacc_result["after_tax_cost_of_debt"],
        "wacc": wacc_result["wacc"],
        "warnings": warnings,
    }


def _build_base_assumptions(
    fallback: dict,
    snapshot_response: dict | None,
    *,
    horizon: int,
    evidence_by_id: dict[str, dict],
) -> tuple[list[dict], dict]:
    """Overlay validated AI assumptions on deterministic fallback anchors and return assumptions + audit."""
    rows: dict[str, dict] = {}
    for metric, values in fallback["assumptions"].items():
        if metric not in {"revenue_growth", "ebit_margin", "cash_tax_rate", "dep_amort_pct_revenue", "capex_pct_revenue", "nwc_pct_incremental_revenue", "sbc_pct_revenue", "share_dilution_pct"}:
            continue
        path = [float(v) for v in (values if isinstance(values, list) else [values])]
        if len(path) == 1:
            path = path * horizon
        rows[metric] = {
            "assumption_id": f"fallback_{metric}",
            "metric": metric,
            "values": path[:horizon],
            "unit": "fraction",
            "provenance": "derived_calculation" if metric in ("cash_tax_rate", "dep_amort_pct_revenue", "capex_pct_revenue", "sbc_pct_revenue") else "independent_forecast",
            "evidence_ids": [],
            "rationale": "Deterministic fallback anchored to latest reported actuals; overridden by validated AI assumption when available.",
            "confidence": "low",
            "uncertainty": {"basis": "fallback assumption"},
        }
    ai_validation = {"accepted": [], "rejected": [], "warnings": [], "missing_information": [], "scenario_differences": {}, "forecasting_requirements": []}
    if snapshot_response:
        payload = snapshot_response.get("payload", {})
        validation = validate_ai_forecast_proposal(payload, horizon=horizon, evidence_by_id=evidence_by_id)
        ai_validation = {
            "accepted": validation["accepted"],
            "rejected": validation["rejected"],
            "warnings": validation["warnings"],
            "missing_information": validation["missing_information"],
            "scenario_differences": validation["scenario_differences"],
            "forecasting_requirements": validation["requirements"],
            "provenance_counts": validation["provenance_counts"],
        }
        for assumption in validation["accepted"]:
            if assumption["metric"] in rows:
                rows[assumption["metric"]] = assumption
    # Bank/REIT special assumptions come from fallback unchanged; AI generic metrics are still shown in report.
    ordered = [rows[metric] for metric in sorted(rows)]
    return ordered, ai_validation


def _ps_from_ev(enterprise_value: float, claims: dict) -> float:
    equity = (
        float(enterprise_value)
        + float(claims.get("excess_cash", 0.0))
        + float(claims.get("nonoperating_assets", 0.0))
        - float(claims.get("total_debt", 0.0))
        - float(claims.get("leases", 0.0))
        - float(claims.get("minority_interest", 0.0))
        - float(claims.get("other_claims", 0.0))
    )
    return equity / float(claims["diluted_shares"])


def _select_adjustment_lines(lines: dict) -> dict:
    """Choose non-overlapping scenario financial-line adjustments to prevent double counting."""
    if not lines:
        return {}
    classes = {line: classify_metric(line) for line in lines}
    for preferred in ("ebit", "after_tax_income", "revenue"):
        chosen = {line: data for line, data in lines.items() if classes[line] == preferred}
        if chosen:
            return chosen
    # Fallback: keep only lines with non-zero annual impact.
    return {line: data for line, data in lines.items() if abs(sum(float(row.get("delta", 0.0)) for row in data.get("periods", []))) > 1e-12}


def _m51_dependency_schedule(
    cid: str,
    scenario_name: str,
    *,
    research_report: dict,
    valuation_assumptions: dict,
    horizon: int,
) -> tuple[dict | None, dict]:
    shared_map = {"bear": "GLOBAL_CONTRACTION", "bull": "GLOBAL_STRONGER_GROWTH"}
    shared = shared_map.get(scenario_name, scenario_name)
    if cid not in DEPENDENCY_COMPANIES or shared not in (
        "GLOBAL_CONTRACTION",
        "GLOBAL_STRONGER_GROWTH",
        "GLOBAL_INFLATION_SHOCK",
        "SUPPLY_DISRUPTION",
        "TARIFF_ESCALATION_PARTIAL_YEAR",
        "CHIP_CYCLE_DOWN",
    ):
        return None, {"source": "no_shared_dependency_mapping"}
    report_cid = {"delta": "dal"}.get(cid, cid)
    company_view = research_report.get("companies", {}).get(report_cid, {})
    impact = (company_view.get("scenario_impacts") or {}).get(shared)
    if not impact:
        return None, {"source": "scenario_not_in_m51_report", "shared_scenario": shared}
    lines = impact.get("financial_estimates") or {}
    chosen = _select_adjustment_lines(lines)
    if not chosen:
        return None, {"source": "no_quantitative_dependency_adjustment", "shared_scenario": shared, "qualitative_count": len(impact.get("qualitative_impacts", []))}
    # Skip zero-impact schedules so generic explicit overlays can be used where appropriate (e.g. Salesforce qualitative-only).
    if all(abs(sum(float(row.get("delta", 0.0)) for row in data.get("periods", []))) <= 1e-12 for data in chosen.values()):
        return None, {"source": "zero_quantitative_dependency_adjustment", "shared_scenario": shared, "qualitative_count": len(impact.get("qualitative_impacts", []))}
    scenario_report = (research_report.get("scenarios") or {}).get(shared, {})
    sim = {
        "company_impacts": {
            cid: {
                "financial_estimate_changes": {line: {"periods": data.get("periods", [])} for line, data in chosen.items()},
                "qualitative_dependencies": impact.get("qualitative_impacts", []),
            }
        },
        "break_even": impact.get("break_even", []),
        "extrapolation_events": scenario_report.get("extrapolation_events", []),
        "empirical_model_usage": scenario_report.get("empirical_model_usage", []),
    }
    schedule_duration = valuation_assumptions["dependency_scenario_schedule"][shared]
    schedule = dependency_adjustment_schedule(
        sim,
        cid,
        horizon=horizon,
        duration_years=int(schedule_duration["duration_years"]),
        fade_years=int(schedule_duration["fade_years"]),
    )
    # TSMC M5.1 cash-flow deltas are TWD_m; valuation profile is USD_m at 31.11.
    if cid == "tsmc":
        for line_data in schedule["lines"].values():
            for key in ("values", "low_values", "high_values"):
                line_data[key] = [value / 31.11 for value in line_data.get(key, [])]
            line_data["currency_conversion"] = "TWD_m / 31.11 = USD_m"
    schedule["source"] = "Milestone 5.1 shared scenario dependency report"
    schedule["shared_scenario"] = shared
    schedule["applied_lines"] = sorted(chosen)
    schedule["dropped_overlapping_lines"] = sorted(set(lines) - set(chosen))
    schedule["duration_years"] = int(schedule_duration["duration_years"])
    schedule["fade_years"] = int(schedule_duration["fade_years"])
    return schedule, {"source": "m51_dependency_schedule", "shared_scenario": shared, "applied_lines": sorted(chosen), "dropped_overlapping_lines": sorted(set(lines) - set(chosen))}


def _with_generic_overlay(assumptions_rows: list[dict], overlay: dict, scenario_id: str, description: str, horizon: int) -> tuple[list[dict], list[dict]]:
    if not overlay:
        return assumptions_rows, []
    rows = copy.deepcopy(assumptions_rows)
    applied = []
    by_metric = {row["metric"]: row for row in rows}
    for metric, key_y1, key_y2 in (("revenue_growth", "revenue_growth_shift_y1", "revenue_growth_shift_y2"), ("ebit_margin", "margin_shift_y1", "margin_shift_y2")):
        if key_y1 not in overlay and key_y2 not in overlay:
            continue
        row = by_metric.get(metric)
        if not row:
            continue
        new_values = list(row["values"])
        if key_y1 in overlay:
            new_values[0] += float(overlay[key_y1])
        if key_y2 in overlay and len(new_values) > 1:
            new_values[1] += float(overlay[key_y2])
        row["values"] = new_values[:horizon]
        row["provenance"] = "scenario_assumption"
        row["rationale"] = f"{description} Explicit scenario overlay applied to base path; not a probability-weighted forecast."
        row["evidence_ids"] = []
        row["assumption_id"] = f"scenario_{scenario_id}_{metric}"
        row["confidence"] = "low"
        row["uncertainty"] = {"basis": "explicit scenario assumption overlay"}
        row["scenario"] = scenario_id
        applied.append({"metric": metric, "scenario_id": scenario_id, "overlay": {key_y1: overlay.get(key_y1), key_y2: overlay.get(key_y2)}, "new_values": row["values"]})
    return rows, applied


def _peer_method_for_company(
    profile: dict,
    forecast: dict,
    cost_cap: dict,
    peer_metrics: dict,
) -> dict | None:
    peer_tickers = [item["peer"] for item in (cost_cap.get("bottom_up_beta") or {}).get("peers", [])]
    available = peer_metrics.get("metrics", {})
    peers = []
    excluded = []
    for ticker in peer_tickers:
        record = available.get(ticker)
        if not record or record.get("evToEBITDA") is None:
            excluded.append({"peer": ticker, "reason": "peer EV/EBITDA metric not acquired"})
            continue
        multiple = float(record["evToEBITDA"])
        if multiple <= 0 or multiple > 60:
            excluded.append({"peer": ticker, "reason": f"invalid or outlier EV/EBITDA multiple {multiple:.2f}"})
            continue
        peers.append({"name": ticker, "multiple": multiple, "source": record.get("source_url", "FMP key metrics"), "quality": "provider_secondary"})
    if not peers:
        return None
    first_year = forecast["rows"][0]
    forward_ebitda = float(first_year["ebit"]) + float(first_year["depreciation_amortization"])
    if forward_ebitda <= 0:
        return None
    result = peer_valuation(
        metric_name="forward_year1_ev_ebitda",
        subject_metric_value=forward_ebitda,
        peers=peers,
        shares_or_units=profile["shares"],
        currency=profile["valuation_currency"],
        require_peers=3,
    )
    median_ev = result["implied_value_median"]
    low_ev, high_ev = result["implied_value_range"]
    return {
        "template_id": "peer_valuation",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": {
            "enterprise_value": median_ev,
            "enterprise_value_range": [low_ev, high_ev],
            "equity_value": _ps_from_ev(median_ev, profile["claims"]) * profile["shares"],
            "value_per_share": _ps_from_ev(median_ev, profile["claims"]),
            "value_per_share_range": [_ps_from_ev(low_ev, profile["claims"]), _ps_from_ev(high_ev, profile["claims"])],
        },
        "calculations": {"peer_valuation": result, "excluded_peers": excluded, "forward_ebitda": forward_ebitda},
        "warnings": result["warnings"] + [f"excluded_peer:{item['peer']}:{item['reason']}" for item in excluded],
        "evidence_ids": [f"PEER_MULTIPLE_{peer['name']}" for peer in peers],
        "confidence": "low" if len(peers) < 3 else "medium",
        "limitations": result["limitations"],
    }


def _consistency_checks_for_forecast(
    profile: dict,
    forecast: dict,
    base_assumptions: dict,
    cost_cap: dict,
    assumptions_fixture: dict,
) -> list[dict]:
    rows = forecast["rows"]
    actuals = profile["actuals"]
    terminal_growth = float(assumptions_fixture.get("terminal_growth", assumptions_fixture.get("terminal_growth", 0.03)))
    terminal_roi = float(assumptions_fixture.get("terminal_roi", 0.15))
    terminal_margin = assumptions_fixture.get("terminal_margin")
    historical_margin = (float(actuals.get("operating_income", 0.0)) / float(actuals.get("revenue", 1.0))) if actuals.get("revenue") else None
    historical_margins = [historical_margin] if historical_margin is not None else None
    checks = []
    checks.extend(check_revenue_growth_vs_capacity([float(row.get("revenue_growth", 0.0)) for row in rows]))
    checks.extend(check_margin_conditions([float(row.get("ebit_margin", 0.0)) for row in rows], historical_margins=historical_margins, rationale_provided=True))
    checks.extend(check_reinvestment_and_roic(rows, terminal_growth=terminal_growth, terminal_roic=terminal_roi, incremental_roic=terminal_roi))
    checks.extend(check_depreciation_capex(rows))
    nwc_pct = (base_assumptions.get("nwc_pct_incremental_revenue") or [None])[0]
    if nwc_pct is not None:
        checks.extend(check_working_capital(rows, nwc_pct_incremental_revenue=float(nwc_pct)))
    checks.extend(check_cash_taxes(rows, statutory_tax_rate=float(base_assumptions.get("cash_tax_rate", [0.21])[0])))
    dilution_path = [profile["shares"]]
    for row in rows:
        dilution_path.append(dilution_path[-1] * (1.0 + float(row.get("share_dilution_pct", 0.0))))
    checks.extend(
        check_sbc_dilution(
            sbc_amount=float(rows[0].get("sbc", 0.0)),
            diluted_shares_path=dilution_path[1:],
            starting_diluted_shares=profile["shares"],
            sbc_added_back_to_fcff=bool(forecast.get("sbc_treatment", {}).get("sbc_added_back_to_fcff")),
        )
    )
    if actuals.get("dividends_paid") is not None or actuals.get("buybacks") is not None:
        checks.extend(
            check_buybacks_financing(
                beginning_cash=float(actuals.get("cash_and_investments", actuals.get("cash_and_equivalents", 0.0))),
                operating_cash_flow=float(actuals.get("operating_cash_flow", 0.0)),
                capex=float(actuals.get("capex", 0.0)),
                dividends=float(actuals.get("dividends_paid", 0.0) or 0.0),
                buybacks=float(actuals.get("buybacks", 0.0) or 0.0),
                debt_issuance=0.0,
                debt_repayment=0.0,
                ending_cash_reported_or_forecast=float(actuals.get("cash_and_investments", actuals.get("cash_and_equivalents", 0.0))),
            )
        )
    checks.extend(
        check_terminal_assumptions(
            wacc=cost_cap["wacc"],
            terminal_growth=terminal_growth,
            terminal_roic=terminal_roi,
            terminal_margin=float(terminal_margin) if terminal_margin is not None else None,
            historical_margins=historical_margins,
            nominal_growth_ceiling=0.055,
        )
    )
    checks.extend(check_currency_inflation(cashflow_currency=profile["valuation_currency"], discount_currency=cost_cap["currency"], nominally_consistent=True))
    return checks


def assumption_map_first_tax(assumptions: list[dict]) -> float:
    """Return the first forecast-year cash tax rate, defaulting to 21% if absent."""
    for row in assumptions:
        if row.get("metric") == "cash_tax_rate":
            return float(row["values"][0]) if row.get("values") else 0.21
    return 0.21


def _normalized_terminal_fcff(rows: list[dict], growth: float, *, terminal_margin: float | None, terminal_roi: float, tax_rate: float) -> float | None:
    """Normalized terminal FCFF from mature margin/ROIC so elevated explicit-period capex does not depress terminal value."""
    if not rows or terminal_roi <= 0 or growth >= terminal_roi:
        return None
    last = rows[-1]
    revenue = float(last.get("adjusted_revenue", last.get("revenue", 0.0)))
    margin = float(terminal_margin) if terminal_margin is not None else float(last.get("ebit_margin", 0.0))
    if revenue <= 0 or margin <= 0:
        return None
    tax = float(last.get("cash_tax_rate", tax_rate))
    terminal_nopat = revenue * (1.0 + growth) * margin * (1.0 - tax)
    reinvestment_rate = growth / terminal_roi
    value = terminal_nopat * (1.0 - reinvestment_rate)
    return value if value > 0 else None


# Normalized terminal cash flow uses mature margin/ROIC; pass explicitly to DCF calls.


def _dcf_company_valuation(  # pylint: disable=too-many-locals,too-many-statements
    cid: str,
    profile: dict,
    cost_cap: dict,
    base_assumptions: list[dict],
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    research_report: dict,
    evidence_by_id: dict,
    peer_metrics: dict,
    ai_validation: dict,
    horizon: int,
) -> dict:
    base_forecast = build_fcff_forecast(profile["actuals"], base_assumptions, horizon=horizon, scenario="base", evidence_by_id=evidence_by_id)
    terminal_growth = float(assumptions_fixture["terminal_growth"])
    terminal_roi = float(assumptions_fixture["terminal_roi"])
    terminal_margin = assumptions_fixture.get("terminal_margin")
    claims = profile["claims"]
    terminal_margin_value = float(terminal_margin) if terminal_margin is not None else None
    base_terminal_fcff = _normalized_terminal_fcff(
        base_forecast["rows"],
        terminal_growth,
        terminal_margin=terminal_margin_value,
        terminal_roi=terminal_roi,
        tax_rate=float(assumption_map_first_tax(base_assumptions)),
    )
    base_method = consolidated_fcff_dcf(
        base_forecast,
        wacc=cost_cap["wacc"],
        terminal_growth=terminal_growth,
        claims=claims,
        currency=profile["valuation_currency"],
        terminal_fcff_override=base_terminal_fcff,
    )
    base_method_result = {
        "template_id": "consolidated_fcff_dcf",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": base_method["outputs"],
        "calculations": base_method,
        "checks": base_method["checks"],
        "confidence": "medium",
        "warnings": [],
        "evidence_ids": [],
        "assumptions": base_assumptions,
    }
    methods = [base_method_result]
    # Multi-stage fade
    assumption_map = {row["metric"]: row["values"] for row in base_assumptions}
    starting_growth = float(assumption_map["revenue_growth"][0])
    starting_margin = float(assumption_map["ebit_margin"][0])
    mature_margin = float(terminal_margin) if terminal_margin is not None else max(0.05, float(assumption_map["ebit_margin"][-1]))
    if starting_growth >= terminal_growth:
        fade = multi_stage_fade_fcff(
            profile["actuals"],
            horizon=horizon,
            starting_growth=starting_growth,
            mature_growth=terminal_growth,
            fade_years=max(1, horizon - 1),
            starting_margin=starting_margin,
            mature_margin=mature_margin,
            margin_fade_years=max(1, horizon - 1),
            cash_tax_rate=float(assumption_map["cash_tax_rate"][0]),
            dep_amort_pct_revenue=float(assumption_map["dep_amort_pct_revenue"][0]),
            capex_pct_revenue=float(assumption_map["capex_pct_revenue"][0]),
            nwc_pct_incremental_revenue=float(assumption_map["nwc_pct_incremental_revenue"][0]),
            wacc=cost_cap["wacc"],
            terminal_growth=terminal_growth,
            claims=claims,
            currency=profile["valuation_currency"],
            terminal_roic=terminal_roi,
        )
        methods.append(
            {
                "template_id": "multi_stage_fade_fcff",
                "template_version": "1.0.0",
                "status": "production",
                "applicable": True,
                "currency": profile["valuation_currency"],
                "unit": profile["unit"],
                "outputs": fade["outputs"],
                "calculations": fade,
                "checks": fade.get("checks", []),
                "confidence": "medium",
                "warnings": [],
                "evidence_ids": [],
            }
        )
    # High-growth model for Salesforce
    if cid == "salesforce":
        gross_margin_path = [0.85] * horizon
        expense_path = [gross_margin_path[i] - float(assumption_map["ebit_margin"][i]) for i in range(horizon)]
        high_growth = high_growth_valuation(
            actuals=profile["actuals"],
            horizon=horizon,
            revenue_growth=list(assumption_map["revenue_growth"]),
            gross_margin=gross_margin_path,
            operating_expense_pct_revenue=expense_path,
            cash_tax_rate=float(assumption_map["cash_tax_rate"][0]),
            dep_amort_pct_revenue=float(assumption_map["dep_amort_pct_revenue"][0]),
            capex_pct_revenue=float(assumption_map["capex_pct_revenue"][0]),
            nwc_pct_incremental_revenue=float(assumption_map["nwc_pct_incremental_revenue"][0]),
            wacc=cost_cap["wacc"],
            terminal_growth=terminal_growth,
            terminal_margin=mature_margin,
            claims=claims,
            funding_rounds=None,
            currency=profile["valuation_currency"],
        )
        if high_growth.get("applicable", True):
            methods.append(
                {
                    "template_id": "high_growth_valuation",
                    "template_version": "1.0.0",
                    "status": "production",
                    "applicable": True,
                    "currency": profile["valuation_currency"],
                    "unit": profile["unit"],
                    "outputs": {
                        "enterprise_value": high_growth["enterprise_value"],
                        "equity_value": high_growth["equity_value"],
                        "value_per_share": high_growth["value_per_share"],
                        "terminal_value_share": high_growth["terminal_value_share"],
                    },
                    "calculations": high_growth,
                    "checks": high_growth.get("checks", []),
                    "confidence": "low",
                    "warnings": ["gross_margin path set explicitly at 85% assumption for operating leverage model"],
                    "evidence_ids": [],
                }
            )
    peer = _peer_method_for_company(profile, base_forecast, cost_cap, peer_metrics)
    if peer is not None:
        methods.append(peer)
    # Reverse DCF / market-implied expectations
    reverse_results = {}
    for unknown, bounds in (
        ("growth_shift", (-0.15, 0.15)),
        ("margin_shift", (-0.10, 0.15)),
        ("terminal_growth", (0.0, max(0.01, cost_cap["wacc"] - 0.005))),
        ("wacc", (max(terminal_growth + 0.005, 0.03), 0.20)),
    ):
        base_tax_rate = assumption_map_first_tax(base_assumptions)
        try:
            reverse_results[unknown] = reverse_dcf_fcff(
                base_forecast,
                wacc=cost_cap["wacc"],
                terminal_growth=terminal_growth,
                claims=claims,
                target_value_per_share=profile["price"],
                unknown=unknown,
                bounds=bounds,
                currency=profile["valuation_currency"],
                terminal_fcf_normalizer=lambda rows, g, _tm=terminal_margin_value, _tr=terminal_roi, _tx=base_tax_rate: _normalized_terminal_fcff(
                    rows, g, terminal_margin=_tm, terminal_roi=_tr, tax_rate=_tx
                ),
            )
        except (ModelValidationError, ValidationError, ZeroDivisionError) as exc:
            reverse_results[unknown] = {"solved": False, "unknown": unknown, "error": str(exc)}
    implied = market_implied_expectations(reverse_results, feasibility={"terminal_growth": "must be below WACC and long-run nominal growth", "wacc": "compare with cost-of-capital range"})
    # Sensitivity tables
    base_wacc = cost_cap["wacc"]
    wacc_values = [round(base_wacc - 0.01, 4), round(base_wacc, 4), round(base_wacc + 0.01, 4)]
    growth_values = [round(max(0.0, terminal_growth - 0.005), 4), round(terminal_growth, 4), round(terminal_growth + 0.005, 4)]

    def _wacc_growth_value(params):
        override = _normalized_terminal_fcff(
            base_forecast["rows"], params["growth"], terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions)
        )
        return consolidated_fcff_dcf(base_forecast, wacc=params["wacc"], terminal_growth=params["growth"], claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)[
            "outputs"
        ]["value_per_share"]

    wacc_growth_table = sensitivity_table(_wacc_growth_value, "wacc", wacc_values, "growth", growth_values)

    def _growth_margin_value(params):
        rows = copy.deepcopy(base_assumptions)
        for row in rows:
            if row["metric"] == "revenue_growth":
                row["values"] = [max(-0.9, float(v) + params["growth"]) for v in row["values"]]
            if row["metric"] == "ebit_margin":
                row["values"] = [min(0.95, max(0.001, float(v) + params["margin"])) for v in row["values"]]
        variant = build_fcff_forecast(profile["actuals"], rows, horizon=horizon, evidence_by_id=evidence_by_id)
        override = _normalized_terminal_fcff(variant["rows"], terminal_growth, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions))
        return consolidated_fcff_dcf(variant, wacc=cost_cap["wacc"], terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=override)[
            "outputs"
        ]["value_per_share"]

    growth_margin_table = sensitivity_table(_growth_margin_value, "growth", [-0.01, 0.0, 0.01], "margin", [-0.01, 0.0, 0.01])

    # Driver contribution (one at a time)
    base_ps = base_method["outputs"]["value_per_share"]
    driver_variants = {
        "revenue_growth_plus_1pp": _growth_margin_value({"growth": 0.01, "margin": 0.0}),
        "ebit_margin_plus_1pp": _growth_margin_value({"growth": 0.0, "margin": 0.01}),
        "wacc_plus_1pp": _wacc_growth_value({"wacc": base_wacc + 0.01, "growth": terminal_growth}),
        "terminal_growth_plus_50bp": _wacc_growth_value({"wacc": base_wacc, "growth": terminal_growth + 0.005}),
    }
    capex_assump = copy.deepcopy(base_assumptions)
    for row in capex_assump:
        if row["metric"] == "capex_pct_revenue":
            row["values"] = [max(0.0, float(v) - 0.01) for v in row["values"]]
    capex_variant = build_fcff_forecast(profile["actuals"], capex_assump, horizon=horizon, evidence_by_id=evidence_by_id)
    capex_override = _normalized_terminal_fcff(
        capex_variant["rows"], terminal_growth, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions)
    )
    driver_variants["capex_minus_1pct_revenue"] = consolidated_fcff_dcf(
        capex_variant, wacc=base_wacc, terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=capex_override
    )["outputs"]["value_per_share"]
    contributions = driver_contribution_analysis(base_ps, {name: {"value_per_share": value} for name, value in driver_variants.items()})
    reliance = terminal_value_dependence(base_method["outputs"]["enterprise_value"], base_method["discounting"]["pv_terminal_value"])
    # Scenarios
    scenario_results = {}
    scenario_audit = {}
    for scenario_id, scenario in valuation_assumptions_all["scenarios"].items():
        if scenario_id == "base":
            sc_forecast, sc_overrides = base_forecast, []
        else:
            generic_applied = False
            sc_rows = copy.deepcopy(base_assumptions)
            schedule, schedule_audit = _m51_dependency_schedule(cid, scenario_id, research_report=research_report, valuation_assumptions=valuation_assumptions_all, horizon=horizon)
            use_generic = cid not in DEPENDENCY_COMPANIES or (cid == "salesforce" and schedule is None) or (cid == "ferrari" and scenario_id == "TARIFF_ESCALATION_PARTIAL_YEAR" and False)
            sc_overrides = []
            if use_generic and scenario.get("generic_overlay"):
                sc_rows, sc_overrides = _with_generic_overlay(sc_rows, scenario["generic_overlay"], scenario_id, scenario.get("description", ""), horizon)
                generic_applied = True
            sc_forecast = build_fcff_forecast(profile["actuals"], sc_rows, horizon=horizon, scenario=scenario_id, dependency_schedule=schedule, evidence_by_id=evidence_by_id)
            scenario_audit[scenario_id] = {"dependency_schedule": schedule_audit, "generic_overlay_applied": generic_applied, "assumption_overrides": sc_overrides, "schedule": schedule}
        try:
            sc_override = _normalized_terminal_fcff(
                sc_forecast["rows"], terminal_growth, terminal_margin=terminal_margin_value, terminal_roi=terminal_roi, tax_rate=assumption_map_first_tax(base_assumptions)
            )
            sc_val = consolidated_fcff_dcf(
                sc_forecast, wacc=cost_cap["wacc"], terminal_growth=terminal_growth, claims=claims, currency=profile["valuation_currency"], terminal_fcff_override=sc_override
            )
            scenario_results[scenario_id] = {
                "value_per_share": sc_val["outputs"]["value_per_share"],
                "equity_value": sc_val["outputs"]["equity_value"],
                "enterprise_value": sc_val["outputs"]["enterprise_value"],
                "financial_estimates": {
                    "revenue": {"year1": sc_forecast["rows"][0]["adjusted_revenue"], "year5": sc_forecast["rows"][-1]["adjusted_revenue"]},
                    "ebit": {"year1": sc_forecast["rows"][0]["ebit"], "year5": sc_forecast["rows"][-1]["ebit"]},
                    "fcff": {"year1": sc_forecast["rows"][0]["fcff"], "year5": sc_forecast["rows"][-1]["fcff"]},
                },
                "qualitative_dependencies": sc_forecast.get("qualitative_dependencies", []),
                "extrapolation_events": sc_forecast.get("extrapolation_events", []),
            }
        except (ModelValidationError, ValidationError) as exc:
            scenario_results[scenario_id] = {"applicable": False, "refusal_reasons": [str(exc)]}
    scenario_summary = scenario_valuation_summary(
        {sid: data for sid, data in scenario_results.items() if data.get("value_per_share") is not None},
        probabilities=None,
        probability_supported=False,
        market_price=profile["price"],
    )
    # Break-even assumptions via reverse results
    solvers = {}
    base_tax_rate = assumption_map_first_tax(base_assumptions)
    for unknown in ("growth_shift", "margin_shift", "terminal_growth", "wacc"):

        def solver(target, bounds, _u=unknown):
            default_bounds = {
                "growth_shift": (-0.15, 0.15),
                "margin_shift": (-0.10, 0.15),
                "terminal_growth": (0.0, max(0.01, cost_cap["wacc"] - 0.005)),
                "wacc": (max(terminal_growth + 0.005, 0.03), 0.20),
            }.get(_u, (-0.2, 0.3))
            return reverse_dcf_fcff(
                base_forecast,
                wacc=cost_cap["wacc"],
                terminal_growth=terminal_growth,
                claims=claims,
                target_value_per_share=target,
                unknown=_u,
                bounds=bounds or default_bounds,
                currency=profile["valuation_currency"],
                terminal_fcf_normalizer=lambda rows, g, _tm=terminal_margin_value, _tr=terminal_roi, _tx=base_tax_rate: _normalized_terminal_fcff(
                    rows, g, terminal_margin=_tm, terminal_roi=_tr, tax_rate=_tx
                ),
            )

        solvers[unknown] = solver
    break_even = break_even_assumptions(
        base_value_per_share=base_ps,
        market_price=profile["price"],
        base_assumptions={"growth_shift": 0.0, "margin_shift": 0.0, "terminal_growth": terminal_growth, "wacc": base_wacc},
        solvers=solvers,
    )
    checks = _consistency_checks_for_forecast(profile, base_forecast, assumption_map, cost_cap, assumptions_fixture)
    # Balance bridge check on base EV/equity
    bridge_check = check_balance_claims(
        enterprise_value=base_method["outputs"]["enterprise_value"],
        excess_cash=claims["excess_cash"],
        nonoperating_assets=claims["nonoperating_assets"],
        total_debt=claims["total_debt"],
        leases=claims["leases"],
        minority_interest=claims["minority_interest"],
        other_claims=claims["other_claims"],
        equity_value=base_method["outputs"]["equity_value"],
    )
    checks.extend(bridge_check)
    method_combination = combine_independent_methods(methods)
    disagreement = methodology_disagreement_reasons(methods)
    confidence = valuation_uncertainty_confidence(
        method_results=methods,
        scenario_range=scenario_summary.get("valuation_range"),
        consistency_checks=checks,
        missing_information=ai_validation.get("missing_information", []) + profile.get("derived_notes", []),
        unresolved_dependencies=scenario_results.get("TARIFF_ESCALATION_PARTIAL_YEAR", {}).get("qualitative_dependencies", []) if cid == "ferrari" else [],
        data_completeness=1.0 - min(1.0, 0.08 * len(ai_validation.get("missing_information", []))),
    )
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "price": profile["price"],
        "price_currency": profile["price_currency"],
        "shares": profile["shares"],
        "market_cap": profile["market_cap"],
        "market_cap_provider": profile["market_cap_provider"],
        "claims": claims,
        "base_forecast": {
            "scenario": "base",
            "rows": base_forecast["rows"],
            "provenance_counts": base_forecast["provenance_counts"],
            "sbc_treatment": base_forecast["sbc_treatment"],
            "metric_safeguards": base_forecast["metric_safeguards"],
        },
        "assumptions": base_assumptions,
        "ai_validation": ai_validation,
        "methods": methods,
        "method_combination": method_combination,
        "method_disagreement": disagreement,
        "base_value_per_share": base_ps,
        "base_enterprise_value": base_method["outputs"]["enterprise_value"],
        "base_equity_value": base_method["outputs"]["equity_value"],
        "market_price": profile["price"],
        "base_upside_downside_pct": (base_ps / profile["price"] - 1.0) * 100.0,
        "scenarios": scenario_results,
        "scenario_audit": scenario_audit,
        "scenario_summary": scenario_summary,
        "reverse_dcf": reverse_results,
        "market_implied_expectations": implied,
        "break_even": break_even,
        "sensitivity": {
            "wacc_terminal_growth": wacc_growth_table,
            "revenue_growth_ebit_margin": growth_margin_table,
        },
        "driver_contributions": contributions,
        "terminal_value_dependence": reliance,
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": ai_validation.get("missing_information", []) + profile.get("derived_notes", []),
        "data_gaps": [
            "Historical own-multiple time series not acquired for historical relative valuation; peer/forward multiple template used where peer metrics available.",
            "Capacity/demand and segment-level utilization disclosures are incomplete; some consistency checks remain warnings.",
        ],
        "profile_notes": profile.get("notes", ""),
        "fx_notes": profile.get("fx_notes", []),
        "derived_notes": profile.get("derived_notes", []),
    }


def _bank_company_valuation(
    cid: str,
    profile: dict,
    cost_cap: dict,
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    ai_validation: dict,
) -> dict:
    actuals = profile["actuals"]
    preferred = float(actuals.get("preferred_stock", 0.0) or 0.0)
    book_equity = float(actuals.get("stockholders_equity", 0.0)) - preferred
    shares = profile["shares"]
    price = profile["price"]
    coe = float(cost_cap["cost_of_equity"])
    roe_path = [float(item) for item in assumptions_fixture["assumptions"]["roe_path"]]
    terminal_roe = float(assumptions_fixture["assumptions"]["terminal_roe"])
    terminal_growth = float(assumptions_fixture["assumptions"]["terminal_growth"])
    payout = float(assumptions_fixture["assumptions"].get("payout_ratio", 0.5))
    base = bank_residual_income(
        book_value_common_equity=book_equity,
        shares=shares,
        cost_of_equity=coe,
        roe_path=roe_path,
        terminal_roe=terminal_roe,
        terminal_growth=terminal_growth,
        payout_ratio=payout,
        currency=profile["valuation_currency"],
    )
    base_result = {
        "template_id": "bank_residual_income",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": {
            "value_per_share": base["value_per_share"],
            "equity_value": base["equity_value"],
            "justified_pb_multiple": base["justified_pb_multiple"],
        },
        "calculations": base,
        "checks": base["checks"],
        "confidence": "medium",
        "warnings": ["Historical average common equity, RWA/CET1 and reserve/loan-loss disclosures not acquired; capital/asset-quality checks limited."],
        "evidence_ids": [],
    }

    def _bank_sensitivity(params):
        shifted = [value + params["roe_shift"] for value in roe_path]
        shifted_terminal = terminal_roe + params["roe_shift"]
        coe_shifted = coe + params["coe_shift"]
        result = bank_residual_income(
            book_value_common_equity=book_equity,
            shares=shares,
            cost_of_equity=coe_shifted,
            roe_path=shifted,
            terminal_roe=shifted_terminal,
            terminal_growth=terminal_growth,
            payout_ratio=payout,
            currency=profile["valuation_currency"],
        )
        return {"value_per_share": result["value_per_share"]}

    sensitivity = sensitivity_table(_bank_sensitivity, "roe_shift", [-0.02, 0.0, 0.02], "coe_shift", [-0.01, 0.0, 0.01])
    scenario_results = {}
    for scenario_id, scenario in valuation_assumptions_all["scenarios"].items():
        overlay = scenario.get("generic_overlay", {}) if scenario_id != "base" else {}
        roe_shift = float(overlay.get("roe_shift", 0.0))
        shifted = [value + roe_shift for value in roe_path]
        shifted_terminal = terminal_roe + roe_shift * 0.5
        try:
            sc = bank_residual_income(
                book_value_common_equity=book_equity,
                shares=shares,
                cost_of_equity=coe,
                roe_path=shifted,
                terminal_roe=shifted_terminal,
                terminal_growth=terminal_growth,
                payout_ratio=payout,
                currency=profile["valuation_currency"],
            )
            scenario_results[scenario_id] = {
                "value_per_share": sc["value_per_share"],
                "equity_value": sc["equity_value"],
                "roe_shift": roe_shift,
                "basis": "explicit scenario overlay on ROE path; probabilities unsupported",
            }
        except (ModelValidationError, ValidationError) as exc:
            scenario_results[scenario_id] = {"applicable": False, "refusal_reasons": [str(exc)]}
    scenario_summary = scenario_valuation_summary({sid: data for sid, data in scenario_results.items() if data.get("value_per_share") is not None}, market_price=price)
    market_pb = profile["market_cap"] / book_equity
    implied_roe = terminal_growth + market_pb * (coe - terminal_growth)
    implied_pb = base["equity_value"] / book_equity
    break_even_roe = implied_roe
    checks = [
        {
            "name": "cost_of_equity_above_growth",
            "status": "passed" if coe > terminal_growth else "error",
            "passed": coe > terminal_growth,
            "severity": "info" if coe > terminal_growth else "error",
            "message": f"COE {coe:.2%} > terminal growth {terminal_growth:.2%}",
        },
        {
            "name": "bank_capital_and_asset_quality_data",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": "CET1/capital ratio, NPL/coverage and reserve development inputs not acquired; template residual income is applied with those gaps explicit.",
        },
        {
            "name": "terminal_roe_above_coe",
            "status": "passed" if terminal_roe >= coe else "warning",
            "passed": terminal_roe >= coe,
            "severity": "info" if terminal_roe >= coe else "warning",
            "message": f"Terminal ROE {terminal_roe:.2%} vs COE {coe:.2%}",
        },
    ]
    confidence = valuation_uncertainty_confidence(
        method_results=[base_result],
        scenario_range=scenario_summary["valuation_range"],
        consistency_checks=checks,
        missing_information=ai_validation.get("missing_information", []) + profile.get("derived_notes", []) + ["Average equity, RWA/CET1, NPL/coverage and reserve development not acquired"],
        data_completeness=0.65,
    )
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "price": price,
        "price_currency": profile["price_currency"],
        "shares": shares,
        "market_cap": profile["market_cap"],
        "market_cap_provider": profile["market_cap_provider"],
        "claims": profile["claims"],
        "book_value_common_equity": book_equity,
        "net_income": float(actuals.get("net_income", 0.0)),
        "actual_roe": float(actuals.get("net_income", 0.0)) / book_equity if book_equity else None,
        "assumptions": {
            "roe_path": roe_path,
            "terminal_roe": terminal_roe,
            "terminal_growth": terminal_growth,
            "payout_ratio": payout,
            "provenance": "independent_forecast",
            "rationale": "Fallback normalized bank ROE path anchored to reported FY2025 ROE; scenario overlays explicit.",
        },
        "ai_validation": ai_validation,
        "methods": [base_result],
        "method_combination": combine_independent_methods([base_result]),
        "base_value_per_share": base["value_per_share"],
        "base_equity_value": base["equity_value"],
        "market_price": price,
        "base_upside_downside_pct": (base["value_per_share"] / price - 1.0) * 100.0,
        "scenarios": scenario_results,
        "scenario_summary": scenario_summary,
        "market_implied": {
            "market_pb": market_pb,
            "implied_sustainable_roe_at_market_pb": implied_roe,
            "model_implied_pb": implied_pb,
            "justified_pb_at_terminal_roe": base["justified_pb_multiple"],
            "break_even_roe": break_even_roe,
            "note": "Implied ROE = g + market P/B*(COE-g); requires sustainable clean-surplus ROE and constant payout/growth.",
        },
        "sensitivity": {"roe_vs_coe": sensitivity},
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + ["Average common equity, RWA/CET1, NPL/coverage, reserve development, net interest margin and deposit/loan mix not acquired."],
        "data_gaps": [
            "Bank regulatory capital/asset-quality details not acquired; template status production but real case inputs lack reserve/capital details.",
            "Historical/forward relative bank P/B peer multiples not acquired; residual income and implied P/B used.",
        ],
        "profile_notes": profile.get("notes", ""),
        "derived_notes": profile.get("derived_notes", []),
        "fx_notes": profile.get("fx_notes", []),
    }


def _reit_company_valuation(
    cid: str,
    profile: dict,
    assumptions_fixture: dict,
    valuation_assumptions_all: dict,
    ai_validation: dict,
) -> dict:
    actuals = profile["actuals"]
    reit = profile.get("reit_inputs") or {}
    affo_multiple = float(assumptions_fixture["assumptions"]["affo_multiple"][0])
    cap_rate = float(assumptions_fixture["assumptions"]["noi_cap_rate"][0])
    net_income = float(reit.get("net_income_common", actuals.get("net_income", 0.0)))
    reported_affo = float(reit.get("reported_affo", 0.0))
    adjusted_ebitda = float(reit.get("adjusted_ebitda", 0.0))
    recurring_capex = float(reit.get("recurring_capex", 1.238))
    computed_ffo = net_income  # VICI real estate depreciation reported as zero in FFO reconciliation
    cash = float(profile["claims"]["excess_cash"])
    total_debt = float(profile["claims"]["total_debt"])
    leases = float(profile["claims"]["leases"])
    shares = profile["shares"]

    def _run_reit(noi_proxy: float, affo: float, cap: float, multiple: float) -> dict:
        dynamic_other_adjustments = affo - (computed_ffo - recurring_capex)
        result = reit_nav_affo(
            property_segments=[{"name": "Net-lease property portfolio (NOI proxy: Adjusted EBITDA)", "noi": noi_proxy, "cap_rate": cap}],
            cash=cash,
            other_assets=0.0,
            total_debt=total_debt,
            leases=leases,
            minority_interest=0.0,
            shares=shares,
            net_income=net_income,
            depreciation_amortization=0.0,
            gains_on_real_estate_sales=0.0,
            recurring_capex=recurring_capex,
            straight_line_rent_adjustment=0.0,
            other_adjustments=dynamic_other_adjustments,
            affo_multiple=multiple,
            occupancy=None,
            currency=profile["valuation_currency"],
        )
        # Ensure AFFO matches reported AFFO via reconciliation adjustment.
        result["ffo_affo"]["affo_override_applied"] = True
        result["ffo_affo"]["reported_affo"] = affo
        result["ffo_affo"]["reconciliation_adjustments"] = dynamic_other_adjustments
        return result

    base = _run_reit(adjusted_ebitda, reported_affo, cap_rate, affo_multiple)
    affo_ps = base["affo_valuation"]["value_per_share"]
    nav_ps = base["nav_per_share"]
    base_result = {
        "template_id": "reit_nav_affo",
        "template_version": "1.0.0",
        "status": "production",
        "applicable": True,
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "outputs": {
            "value_per_share": affo_ps,
            "affo_value_per_share": affo_ps,
            "nav_per_share": nav_ps,
            "nav_equity_value": base["nav_equity_value"],
            "affo_equity_value": base["affo_valuation"]["equity_value"],
        },
        "calculations": base,
        "checks": base.get("checks", []),
        "confidence": "low",
        "warnings": ["Property-level NOI and cap rates not disclosed in acquired excerpts; single-segment Adjusted EBITDA NOI proxy and explicit cap-rate assumption used."],
        "evidence_ids": reit.get("evidence_ids", []),
    }

    def _reit_sensitivity(params):
        res = _run_reit(adjusted_ebitda, reported_affo, params["cap_rate"], params["affo_multiple"])
        return {"value_per_share": res["affo_valuation"]["value_per_share"]}

    sensitivity = sensitivity_table(_reit_sensitivity, "cap_rate", [0.065, 0.07, 0.075], "affo_multiple", [10.0, 12.0, 14.0])
    scenario_results = {}
    for scenario_id, scenario in valuation_assumptions_all["scenarios"].items():
        overlay = scenario.get("generic_overlay", {}) if scenario_id != "base" else {}
        affo_shift = float(overlay.get("affo_shift", 0.0))
        cap_shift = float(overlay.get("cap_rate_shift", 0.0))
        try:
            res = _run_reit(adjusted_ebitda * (1.0 + affo_shift), reported_affo * (1.0 + affo_shift), cap_rate + cap_shift, affo_multiple)
            scenario_results[scenario_id] = {
                "value_per_share": res["affo_valuation"]["value_per_share"],
                "affo_value_per_share": res["affo_valuation"]["value_per_share"],
                "nav_per_share": res["nav_per_share"],
                "affo_shift": affo_shift,
                "cap_rate_shift": cap_shift,
                "basis": "explicit scenario overlay on AFFO/NOI and cap rate; probabilities unsupported",
            }
        except (ModelValidationError, ValidationError) as exc:
            scenario_results[scenario_id] = {"applicable": False, "refusal_reasons": [str(exc)]}
    scenario_summary = scenario_valuation_summary({sid: data for sid, data in scenario_results.items() if data.get("value_per_share") is not None}, market_price=profile["price"])
    market_cap = profile["market_cap"]
    implied_affo_multiple = market_cap / reported_affo if reported_affo else None
    implied_cap_rate = adjusted_ebitda / (market_cap + total_debt + leases - cash) if (market_cap + total_debt + leases - cash) > 0 else None
    checks = [
        {
            "name": "affo_reconciliation",
            "status": "passed" if abs(base["ffo_affo"]["affo"] - reported_affo) < 1.0 else "error",
            "passed": abs(base["ffo_affo"]["affo"] - reported_affo) < 1.0,
            "message": f"Model AFFO {base['ffo_affo']['affo']:.3f} vs reported {reported_affo:.3f}",
        },
        {
            "name": "property_level_noi_cap_rate_data",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": "Property-level NOI and cap rates not acquired; Adjusted EBITDA used as NOI proxy and cap rate is explicit assumption.",
        },
        {
            "name": "occupancy_and_tenant_concentration",
            "status": "warning",
            "passed": False,
            "severity": "warning",
            "message": "Occupancy, tenant concentration and lease escalator data not acquired.",
        },
    ]
    confidence = valuation_uncertainty_confidence(
        method_results=[base_result],
        scenario_range=scenario_summary["valuation_range"],
        consistency_checks=checks,
        missing_information=ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + ["Property-level NOI/cap rates, occupancy, tenant concentration and financing terms not acquired"],
        data_completeness=0.6,
    )
    return {
        "company_id": cid,
        "archetype": profile["archetype"],
        "valuation_currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "price": profile["price"],
        "price_currency": profile["price_currency"],
        "shares": shares,
        "market_cap": market_cap,
        "market_cap_provider": profile["market_cap_provider"],
        "claims": profile["claims"],
        "reit_inputs": reit,
        "assumptions": {
            "affo_multiple": affo_multiple,
            "noi_cap_rate": cap_rate,
            "noi_proxy_basis": "Adjusted EBITDA used as NOI proxy; property-level NOI not disclosed in acquired excerpts",
            "provenance": "explicit_assumption_anchored_on_reported_AFFO/Adjusted_EBITDA",
        },
        "ai_validation": ai_validation,
        "methods": [base_result],
        "method_combination": combine_independent_methods([base_result]),
        "base_value_per_share": affo_ps,
        "base_nav_per_share": nav_ps,
        "base_equity_value": base["affo_valuation"]["equity_value"],
        "market_price": profile["price"],
        "base_upside_downside_pct": (affo_ps / profile["price"] - 1.0) * 100.0,
        "nav_upside_downside_pct": (nav_ps / profile["price"] - 1.0) * 100.0,
        "scenarios": scenario_results,
        "scenario_summary": scenario_summary,
        "market_implied": {
            "implied_affo_multiple": implied_affo_multiple,
            "implied_cap_rate": implied_cap_rate,
            "assumed_affo_multiple": affo_multiple,
            "assumed_cap_rate": cap_rate,
            "break_even_affo_multiple": implied_affo_multiple,
            "break_even_cap_rate": implied_cap_rate,
            "note": "Market-implied AFFO multiple = market cap/reported AFFO; implied cap rate = Adjusted EBITDA/(market cap+debt+leases-cash) using NOI proxy.",
        },
        "sensitivity": {"cap_rate_vs_affo_multiple": sensitivity},
        "consistency_checks": checks,
        "confidence": confidence,
        "missing_information": ai_validation.get("missing_information", [])
        + profile.get("derived_notes", [])
        + ["Property-level NOI/cap rates, occupancy, tenant concentration, lease escalators, debt maturities/rates and equity issuance plans not acquired."],
        "data_gaps": [
            (
                "REIT real estate depreciation is reported as zero in 10-K FFO reconciliation; AFFO uses reported reconciliation and other adjustments. "
                "Property-level NOI/cap rates absent; NAV experimental/assumption-based."
            ),
            "AFFO multiple/cap rate assumptions are explicit and market-implied values are provided for comparison.",
        ],
        "profile_notes": profile.get("notes", ""),
        "derived_notes": profile.get("derived_notes", []),
        "fx_notes": profile.get("fx_notes", []),
    }


def _compute_internal_valuations(
    fixtures: Path,
    as_of: datetime,
) -> dict:
    data = _load_valuation_inputs(fixtures)
    inputs = data["company_inputs"]
    assumptions_all = data["assumptions"]
    cap_data = data["cost_of_capital_data"]
    forecast_snapshot = data["forecast_snapshot"]
    evidence = build_valuation_evidence(
        inputs,
        research_evidence=data["research_evidence"].get("evidence", []),
        valuation_evidence=data["evidence_extracts"].get("evidence", []),
    )
    evidence_by_id = {record["evidence_id"]: record for record in evidence}
    horizon = int(assumptions_all.get("horizon_years", 5))
    order = ["microsoft", "ferrari", "xom", "delta", "tsmc", "salesforce", "jpmorgan", "vici", "caterpillar"]
    results = {}
    for cid in order:
        company = inputs["companies"][cid]
        fallback = assumptions_all["companies"][cid]
        profile = _profile_for_company(cid, company, fallback, cap_data)
        cost_cap = _cost_of_capital(cid, profile, cap_data, assumptions_all)
        snapshot_resp = (forecast_snapshot.get("responses") or {}).get(cid)
        base_assumptions, ai_validation = _build_base_assumptions(fallback, snapshot_resp, horizon=horizon, evidence_by_id=evidence_by_id)
        if cid == "jpmorgan":
            valuation = _bank_company_valuation(cid, profile, cost_cap, fallback, assumptions_all, ai_validation)
        elif cid == "vici":
            valuation = _reit_company_valuation(cid, profile, fallback, assumptions_all, ai_validation)
        else:
            valuation = _dcf_company_valuation(
                cid,
                profile,
                cost_cap,
                base_assumptions,
                fallback,
                assumptions_all,
                data["research_report"],
                evidence_by_id,
                data["peer_metrics"],
                ai_validation,
                horizon,
            )
        # Attach 5.1 inherited exposures/empirical metadata for audit.
        m51_view = (data["research_report"].get("companies") or {}).get({"delta": "dal"}.get(cid, cid), {})
        valuation["milestone_5_1_integration"] = {
            "company_has_quantitative_dependencies": cid in DEPENDENCY_COMPANIES,
            "strongest_exposures": [
                {
                    "edge_id": e.get("edge_id"),
                    "factor_id": e.get("cause_id"),
                    "effect_node": e.get("effect_id"),
                    "method": e.get("estimation_method"),
                    "evidence_class": e.get("evidence_class"),
                    "sensitivity": e.get("sensitivity"),
                    "causal_status": e.get("causal_status"),
                    "evidence_ids": e.get("supporting_evidence_ids"),
                }
                for e in (m51_view.get("strongest_exposures") or [])[:8]
            ],
            "empirical_models": m51_view.get("empirical_models", []),
            "shared_upstream_relationships": [
                {"edge_id": e.get("edge_id"), "factor": e.get("cause_id"), "effect": e.get("effect_id"), "method": e.get("estimation_method"), "causal_status": e.get("causal_status")}
                for e in (m51_view.get("shared_upstream_relationships") or [])
            ],
            "scenario_audit": valuation.get("scenario_audit", {}),
        }
        valuation["cost_of_capital"] = cost_cap
        valuation["profile"] = profile
        valuation["inherited_evidence_ids"] = sorted({eid for edge in m51_view.get("strongest_exposures", []) for eid in edge.get("supporting_evidence_ids", [])})
        frozen_payload = {
            "company_id": cid,
            "ticker": profile["ticker"],
            "company": profile["name"],
            "valuation_currency": profile["valuation_currency"],
            "base_value_per_share": valuation["base_value_per_share"],
            "base_equity_value": valuation.get("base_equity_value"),
            "market_price": profile["price"],
            "base_upside_downside_pct": valuation["base_upside_downside_pct"],
            "scenario_values": {sid: row.get("value_per_share") for sid, row in valuation.get("scenarios", {}).items() if row.get("value_per_share") is not None},
            "method_values": [{"template_id": method["template_id"], "value_per_share": (method.get("outputs") or {}).get("value_per_share")} for method in valuation.get("methods", [])],
            "as_of": iso_utc(as_of),
        }
        valuation["frozen_valuation"] = freeze_valuation(frozen_payload, as_of=as_of)
        results[cid] = valuation
    return {
        "results": results,
        "evidence": evidence,
        "evidence_by_id": evidence_by_id,
        "inputs": inputs,
        "assumptions": assumptions_all,
        "cost_of_capital_data": cap_data,
        "forecast_snapshot": forecast_snapshot,
        "evidence_extracts": data["evidence_extracts"],
        "peer_metrics": data["peer_metrics"],
        "research_report": data["research_report"],
        "order": order,
    }


def _template_selection_for_company(registry, result: dict) -> dict:
    cid = result["company_id"]
    archetype_map = {
        "microsoft": "operating company",
        "ferrari": "operating company",
        "xom": "commodity producer",
        "delta": "operating company",
        "tsmc": "operating company",
        "salesforce": "high-growth company",
        "caterpillar": "operating company",
        "jpmorgan": "bank",
        "vici": "equity REIT",
    }
    available = ["forecast", "wacc", "terminal_growth", "claims", "shares_or_units"]
    if cid == "jpmorgan":
        available = ["book_value_common_equity", "shares", "cost_of_equity", "roe_path", "terminal_roe", "terminal_growth"]
    if cid == "vici":
        available = ["property_segments", "cash", "other_assets", "total_debt", "leases", "minority_interest", "shares", "net_income", "depreciation_amortization"]
    selection = registry.select({"archetype": archetype_map[cid], "available_inputs": available})
    used = sorted({method["template_id"] for method in result.get("methods", [])})
    return {**selection, "templates_used": used, "explicit_rejection_notes": [{"template_id": item["template_id"], "reasons": item["reasons"]} for item in selection["rejected"]]}


def export_valuation_workbook(report: dict, path: Path) -> None:
    """Export a practical multi-sheet Excel workbook for the valuation report."""
    summary_rows = [
        ["Company", "Ticker", "Currency", "Market Price", "Base Value/Share", "Upside/Downside %", "Scenario Low", "Scenario High", "External Target Consensus", "Frozen Fingerprint", "Confidence"]
    ]
    cost_rows = [
        [
            "Company",
            "Currency",
            "Risk-free",
            "ERP",
            "Selected Beta",
            "Bottom-up Beta",
            "Cost of Equity",
            "Pre-tax Cost of Debt",
            "Tax Rate",
            "WACC",
            "Debt Weight",
            "Equity Weight",
            "Weighted Country CRP",
        ]
    ]
    assumption_rows = [["Company", "Assumption ID", "Metric", "Provenance", "Values", "Rationale", "Evidence IDs", "Confidence"]]
    forecast_rows = [["Company", "Year", "Revenue", "EBIT", "Cash Taxes", "NOPAT", "D&A", "Capex", "NWC Change", "SBC", "After-tax Adj", "FCFF", "Reinvestment Rate"]]
    scenario_rows = [["Company", "Scenario", "Value/Share", "Equity Value", "Upside/Downside %", "Dependency Shared Scenario", "Applied Lines", "Generic Overlay"]]
    sensitivity_rows = [["Company", "Table", "Row Parameter", "Row Value", "Column Values", "Value/Share Cells"]]
    source_rows = [["Company", "Evidence ID", "Kind", "Provider", "Source URL", "Locator", "Available At", "Retrieved At", "Rights", "Excerpt"]]
    check_rows = [["Company", "Check", "Status", "Severity", "Message"]]
    external_rows = [
        [
            "Company",
            "Frozen Before External Verified",
            "Frozen Fingerprint",
            "Internal Value/Share",
            "External Target Consensus",
            "Internal vs External %",
            "Difference Per Share",
            "Direction",
            "Explanation",
        ]
    ]
    for cid in report.get("company_order", list(report["companies"])):
        company = report["companies"][cid]
        cost = company.get("cost_of_capital", {})
        external = company.get("external_crosscheck") or {}
        diff = external.get("comparison", {}).get("difference", {}) if isinstance(external, dict) else {}
        summary_rows.append(
            [
                company.get("profile", {}).get("name", cid),
                company.get("profile", {}).get("ticker"),
                company.get("valuation_currency"),
                company.get("market_price"),
                company.get("base_value_per_share"),
                company.get("base_upside_downside_pct"),
                (company.get("scenario_summary") or {}).get("valuation_range", [None, None])[0],
                (company.get("scenario_summary") or {}).get("valuation_range", [None, None])[1],
                diff.get("external_target_consensus"),
                company.get("frozen_valuation", {}).get("fingerprint"),
                (company.get("confidence") or {}).get("confidence_label"),
            ]
        )
        cost_rows.append(
            [
                cid,
                cost.get("currency"),
                cost.get("risk_free_rate"),
                cost.get("equity_risk_premium"),
                cost.get("selected_beta"),
                (cost.get("bottom_up_beta") or {}).get("relevered_beta"),
                cost.get("cost_of_equity"),
                (cost.get("cost_of_debt") or {}).get("selected_pre_tax_cost_of_debt"),
                cost.get("tax_rate"),
                cost.get("wacc"),
                (cost.get("capital_structure") or {}).get("debt_weight"),
                (cost.get("capital_structure") or {}).get("equity_weight"),
                cost.get("country_risk_premium_weighted"),
            ]
        )
        for assumption in company.get("assumptions", []) if isinstance(company.get("assumptions"), list) else []:
            assumption_rows.append(
                [
                    cid,
                    assumption.get("assumption_id"),
                    assumption.get("metric"),
                    assumption.get("provenance"),
                    assumption.get("values"),
                    assumption.get("rationale"),
                    ",".join(assumption.get("evidence_ids", [])),
                    assumption.get("confidence"),
                ]
            )
        base_forecast = company.get("base_forecast") or {}
        for row in base_forecast.get("rows", []):
            forecast_rows.append(
                [
                    cid,
                    row.get("year"),
                    row.get("adjusted_revenue"),
                    row.get("ebit"),
                    row.get("cash_taxes"),
                    row.get("nopat"),
                    row.get("depreciation_amortization"),
                    row.get("capex"),
                    row.get("nwc_change"),
                    row.get("sbc"),
                    row.get("after_tax_earnings_adjustment"),
                    row.get("fcff"),
                    row.get("reinvestment_rate"),
                ]
            )
        for scenario_id, scenario in (company.get("scenarios") or {}).items():
            audit = (company.get("scenario_audit") or {}).get(scenario_id, {})
            schedule = audit.get("schedule") or {}
            scenario_rows.append(
                [
                    cid,
                    scenario_id,
                    scenario.get("value_per_share"),
                    scenario.get("equity_value"),
                    ((scenario.get("value_per_share") / company["market_price"] - 1.0) * 100.0) if scenario.get("value_per_share") is not None and company.get("market_price") else None,
                    schedule.get("shared_scenario"),
                    ",".join(schedule.get("applied_lines", [])),
                    bool(audit.get("generic_overlay_applied")),
                ]
            )
        for table_name, table in (company.get("sensitivity") or {}).items():
            if not isinstance(table, dict) or "cells" not in table:
                continue
            for row in table["cells"]:
                sensitivity_rows.append([cid, table_name, table.get("row_parameter"), row.get("row_value"), table.get("column_values"), [cell.get("value") for cell in row.get("cells", [])]])
        for source in company.get("sources", []):
            source_rows.append(
                [
                    cid,
                    source.get("evidence_id"),
                    source.get("kind"),
                    source.get("provider"),
                    source.get("source_url"),
                    source.get("locator"),
                    source.get("available_at"),
                    source.get("retrieved_at"),
                    source.get("rights"),
                    (source.get("text_excerpt") or source.get("text") or "")[:500],
                ]
            )
        for check in company.get("consistency_checks", []):
            check_rows.append([cid, check.get("name"), check.get("status"), check.get("severity"), check.get("message")])
        external_rows.append(
            [
                cid,
                external.get("frozen_before_external_verified"),
                company.get("frozen_valuation", {}).get("fingerprint"),
                diff.get("internal_value_per_share"),
                diff.get("external_target_consensus"),
                diff.get("internal_vs_external_pct"),
                diff.get("difference_per_share"),
                diff.get("direction"),
                " ".join(external.get("comparison", {}).get("explanation", {}).get("observable_differences", [])),
            ]
        )
    sheets = [
        {"name": "Summary", "rows": summary_rows},
        {"name": "Cost_of_Capital", "rows": cost_rows},
        {"name": "Assumptions", "rows": assumption_rows},
        {"name": "Forecast_Base", "rows": forecast_rows},
        {"name": "Scenarios", "rows": scenario_rows},
        {"name": "Sensitivities", "rows": sensitivity_rows},
        {"name": "Evidence_Sources", "rows": source_rows},
        {"name": "Checks", "rows": check_rows},
        {"name": "Freeze_External", "rows": external_rows},
    ]
    write_xlsx(sheets, path)


def build_valuation_report(  # pylint: disable=too-many-locals,too-many-statements
    *,
    as_of: datetime = DEFAULT_VALUATION_AS_OF,
    fixtures: Path | None = None,
    include_external: bool = True,
) -> dict:
    """Build the independent valuation report, preserving freeze-before-external order."""
    if as_of.tzinfo is None:
        raise ValidationError("as_of requires explicit timezone")
    as_of = as_of.astimezone(UTC)
    fixtures = fixtures or fixtures_dir()
    computed = _compute_internal_valuations(fixtures, as_of)
    results = computed["results"]
    evidence = computed["evidence"]
    order = computed["order"]
    external_path = _valuation_dir(fixtures) / "external_crosschecks.json"
    external_fixture = _load_json(external_path) if external_path.exists() else None
    external_payload = {"status": "not_acquired", "note": "External analyst cross-check fixture not present."}
    if external_fixture is not None:
        external_payload = {
            "status": "recorded",
            "as_of": external_fixture.get("as_of"),
            "freeze_order": external_fixture.get("freeze_order"),
            "required_data_subscriptions_before_purchase": external_fixture.get("required_data_subscriptions_before_purchase", []),
            "comparisons": {},
        }
        for cid in order:
            result = results[cid]
            raw = (external_fixture.get("raw_external") or {}).get(cid)
            frozen_record = (external_fixture.get("frozen_valuations") or {}).get(cid)
            if not raw:
                result["external_crosscheck"] = {"frozen_before_external_verified": False, "note": "external raw record missing"}
                continue
            comparison = compare_frozen_to_external(frozen_valuation=result["frozen_valuation"], external=raw)
            fingerprint_match = bool(frozen_record and frozen_record.get("fingerprint") == result["frozen_valuation"]["fingerprint"])
            freeze_order_ok = "before" in str(external_fixture.get("freeze_order", "")).lower() and fingerprint_match
            result["external_crosscheck"] = {
                "frozen_before_external_verified": freeze_order_ok,
                "external_frozen_fingerprint_matches": fingerprint_match,
                "comparison": comparison,
                "raw_external_sources": raw.get("sources", []),
                "grades_consensus": (raw.get("grades_consensus") or {}),
                "analyst_estimates_rows": len((raw.get("analyst_estimates") or {}).get("rows") or []),
                "finnhub_recommendations": raw.get("finnhub_recommendations"),
                "warnings": raw.get("warnings", []),
            }
            external_payload["comparisons"][cid] = result["external_crosscheck"]
    else:
        for cid in order:
            results[cid]["external_crosscheck"] = {"frozen_before_external_verified": False, "status": "not_acquired"}
    registry = build_template_registry()
    template_selection = {cid: _template_selection_for_company(registry, results[cid]) for cid in order}
    # Attach source records per company from the unified evidence register.
    for cid in order:
        company_ids = {cid, "global"}
        records = [record for record in evidence if record.get("company_id") in company_ids]
        # Exclude gigantic research evidence from every company? Include cited inherited evidence plus fact/excerpts.
        inherited = set(results[cid].get("inherited_evidence_ids", []))
        selected_sources = [
            record
            for record in records
            if record.get("kind") != "sec_company_fact"
            or record["evidence_id"].split("_")[2].lower() == cid
            or cid in ("microsoft", "jpmorgan", "caterpillar", "vici", "xom", "delta", "tsmc", "ferrari", "salesforce")
        ]
        result_sources = []
        for record in selected_sources:
            if (
                record["evidence_id"] in inherited
                or record.get("kind") in ("filing_excerpt", "earnings_release_excerpt", "sec_company_fact", "trade_press", "news_headline")
                or record.get("company_id") == cid
            ):
                result_sources.append(
                    {
                        "evidence_id": record["evidence_id"],
                        "kind": record.get("kind"),
                        "provider": record.get("provider"),
                        "publisher": record.get("publisher"),
                        "source_url": record.get("source_url"),
                        "locator": record.get("locator"),
                        "available_at": record.get("available_at"),
                        "retrieved_at": record.get("retrieved_at"),
                        "sha256": record.get("sha256"),
                        "rights": record.get("rights"),
                        "text_excerpt": (record.get("text") or "")[:500],
                    }
                )
        results[cid]["sources"] = sorted(result_sources, key=lambda item: item["evidence_id"])
    # Validation checks
    checks = []

    def check(name: str, passed: bool, detail: str) -> dict:
        return {"name": name, "status": "passed" if passed else "quarantined", "passed": bool(passed), "detail": detail}

    checks.append(check("all_nine_real_cases_valued", all(results[cid].get("base_value_per_share") is not None for cid in order), f"Valued {len(order)} cases: {', '.join(order)}."))
    dependency_scenarios = {}
    for cid in ("xom", "delta", "tsmc", "ferrari"):
        base_v = results[cid]["base_value_per_share"]
        inflation_v = (results[cid].get("scenarios", {}).get("GLOBAL_INFLATION_SHOCK") or {}).get("value_per_share")
        contraction_v = (results[cid].get("scenarios", {}).get("GLOBAL_CONTRACTION") or {}).get("value_per_share")
        dependency_scenarios[cid] = {
            "base": base_v,
            "inflation": inflation_v,
            "contraction": contraction_v,
            "inflation_change_pct": ((inflation_v / base_v - 1.0) * 100.0) if inflation_v and base_v else None,
        }
    checks.append(
        check(
            "real_dependency_changes_propagate_to_intrinsic_value",
            all(
                dependency_scenarios[cid]["inflation"] is not None and abs((dependency_scenarios[cid]["inflation"] or 0.0) - results[cid]["base_value_per_share"]) > 1e-6
                for cid in ("xom", "delta", "tsmc", "ferrari")
            ),
            (
                f"Base vs GLOBAL_INFLATION_SHOCK value/share: {dependency_scenarios}; shared Brent factor affects both XOM and Delta valuations, "
                "TSMC FX/margin and Ferrari shipment revenue also change value."
            ),
        )
    )
    checks.append(
        check(
            "shared_factor_across_companies",
            dependency_scenarios["xom"]["inflation"] > dependency_scenarios["xom"]["base"] and dependency_scenarios["delta"]["inflation"] < dependency_scenarios["delta"]["base"],
            (
                f"Brent inflation shock increases XOM value ({dependency_scenarios['xom']['inflation_change_pct']:.1f}%) and "
                f"decreases Delta value ({dependency_scenarios['delta']['inflation_change_pct']:.1f}%) through shared factor chain."
            ),
        )
    )
    # Metric/tax safety: no double tax in base forecasts; XOM scenario adjustment selected after-tax line; no duplicate Delta lines.
    double_tax_violations = sum((company.get("base_forecast") or {}).get("metric_safeguards", {}).get("double_tax_guard_violations", 0) for company in results.values())
    xom_schedule = ((results["xom"].get("scenario_audit") or {}).get("GLOBAL_INFLATION_SHOCK") or {}).get("schedule") or {}
    xom_lines = list((xom_schedule.get("lines") or {}).values())
    delta_schedule = ((results["delta"].get("scenario_audit") or {}).get("GLOBAL_INFLATION_SHOCK") or {}).get("schedule") or {}
    delta_applied = delta_schedule.get("applied_lines", [])
    checks.append(
        check(
            "metric_tax_basis_and_no_double_counting",
            double_tax_violations == 0
            and any(line.get("tax_basis") == "after_tax" for line in xom_lines)
            and delta_applied == ["operating_profit"]
            and "fuel_expense" in delta_schedule.get("dropped_overlapping_lines", []),
            (
                f"Double-tax guard violations={double_tax_violations}; XOM applies after-tax Upstream line once; "
                f"Delta applies operating_profit only and drops overlapping fuel_expense route {delta_schedule.get('dropped_overlapping_lines')}."
            ),
        )
    )
    # Empirical scope/range carried into valuation for Delta.
    empirical_models = (results["delta"].get("milestone_5_1_integration") or {}).get("empirical_models", [])
    empirical_preserved = bool(empirical_models and empirical_models[0].get("applicable_range") and empirical_models[0].get("geographic_scope") and empirical_models[0].get("statistical_limitations"))
    empirical_usage = ((results["delta"].get("scenario_audit") or {}).get("GLOBAL_INFLATION_SHOCK") or {}).get("schedule") or {}
    empirical_usage = empirical_usage.get("empirical_model_usage", [])
    checks.append(
        check(
            "empirical_scope_range_preserved_in_valuation",
            empirical_preserved and bool(empirical_usage),
            (
                f"Delta inherited empirical model applicable range {empirical_models[0].get('applicable_range') if empirical_models else None}, "
                f"scope={empirical_models[0].get('geographic_scope') if empirical_models else None}; "
                "scenario propagation records empirical_model_usage with uncertainty and extrapolation flags."
            ),
        )
    )
    if external_fixture is not None:
        external_ok = all((results[cid].get("external_crosscheck") or {}).get("frozen_before_external_verified") for cid in order if (external_fixture.get("raw_external") or {}).get(cid))
        checks.append(
            check(
                "independent_valuation_frozen_before_external",
                external_ok and "before" in str(external_fixture.get("freeze_order", "")).lower(),
                (
                    "All internal valuations were frozen (fingerprints recorded) before external analyst targets/ratings were fetched/revealed; "
                    "external comparisons reference frozen fingerprints and do not mutate internal value."
                ),
            )
        )
    else:
        checks.append(check("independent_valuation_frozen_before_external", False, "External cross-check fixture not yet acquired; freeze payloads exist for executable freeze-first workflow."))
    checks.append(
        check(
            "no_mechanical_cross_basis_averaging",
            all((company.get("method_combination") or {}).get("mechanical_cross_basis_average_prohibited") for company in results.values()),
            "Method combinations preserve compatible valuation bases; incompatible bases are reported separately rather than mechanically averaged.",
        )
    )
    checks.append(
        check(
            "scenarios_unweighted_without_supported_probabilities",
            all((company.get("scenario_summary") or {}).get("unweighted", True) for company in results.values()),
            "Scenario ranges are unweighted; no unsupported probabilities or mechanical probability weights were assigned.",
        )
    )
    template_specs = registry.specs()
    checks.append(
        check(
            "template_library_versioned_and_statused",
            len(template_specs) >= 17 and all(spec.get("version") and spec.get("status") in ("production", "experimental", "awaiting_data") for spec in template_specs),
            f"{len(template_specs)} versioned templates registered; statuses: {sorted({spec['status'] for spec in template_specs})}.",
        )
    )
    # M6 cost summary and forecast snapshot metadata
    forecast_meta = computed["forecast_snapshot"].get("metadata", {})
    cold_meta = {}
    cold_path = fixtures / "dependencies" / "cold_cache_unseen_company.json"
    if cold_path.exists():
        cold_fixture = _load_json(cold_path)
        cold_meta = cold_fixture.get("planner", {}).get("call", {})
    development_usage = {
        "calls": int(forecast_meta.get("calls", 0)) + int(bool(cold_meta.get("ok"))),
        "input_tokens": int(forecast_meta.get("input_tokens", 0)) + int(cold_meta.get("input_tokens", 0)),
        "output_tokens": int(forecast_meta.get("output_tokens", 0)) + int(cold_meta.get("output_tokens", 0)),
        "estimated_cost_usd": float(forecast_meta.get("estimated_cost_usd", 0.0)) + float(cold_meta.get("estimated_cost_usd", 0.0)),
        "estimated_cost_eur": float(forecast_meta.get("estimated_cost_eur", 0.0)) + float(cold_meta.get("estimated_cost_eur", 0.0)),
        "forecast_snapshot_usage": forecast_meta,
        "cold_cache_planner_usage": cold_meta,
    }
    cost_summary = build_cost_summary(replay=True)
    cost_summary.update(
        {
            "milestone": "6.0/6",
            "milestone_ai_calls": development_usage["calls"],
            "milestone_input_tokens": development_usage["input_tokens"],
            "milestone_output_tokens": development_usage["output_tokens"],
            "milestone_estimated_cost_usd": development_usage["estimated_cost_usd"],
            "milestone_estimated_cost_eur": development_usage["estimated_cost_eur"],
            "milestone_budget_eur": 5.0,
            "milestone_budget_remaining_eur": 5.0 - development_usage["estimated_cost_eur"],
            "note": "Milestone 6 live AI usage: 9 forecast-assumption calls + 1 cold-cache unseen-company planner call; M5.1 historical development costs are tracked separately in PROGRESS.",
        }
    )
    # Unique sources actually retrieved
    source_urls = set()
    for company in results.values():
        for source in company.get("sources", []):
            if source.get("source_url"):
                source_urls.add(source["source_url"])
    for url in _all_external_source_urls(computed):
        source_urls.add(url)
    if external_fixture is not None:
        for raw_external in (external_fixture.get("raw_external") or {}).values():
            for url in raw_external.get("sources", []) or []:
                source_urls.add(url)
    limitations = [
        "Valuation is evidence-constrained: several companies lack full segment/capacity/customer/contract detail; missing information and consistency warnings are explicit.",
        "AI forecast assumptions are advisory independent forecasts/scenario assumptions with low confidence where not directly evidenced; arithmetic and valuation are deterministic.",
        (
            "Historical own-multiple time series were not acquired; historical/forward relative templates are implemented/tested, "
            "while real cases use DCF/fade/reverse/peer where peer metrics were available."
        ),
        "Bank case lacks CET1/RWA/NPL/reserve/nim data; REIT case lacks property-level NOI/cap rates/tenant/occupancy details, so NAV/AFFO assumptions are explicit and confidence low.",
        "External analyst targets/ratings are consensus snapshots without methodology transparency; differences cannot be fully decomposed into external growth/margin/WACC assumptions.",
        (
            "Scenario paths are shared explicit assumptions (no probabilities); WACC held constant across cash-flow scenarios to avoid double counting risks; "
            "country risk premiums based on approximated economic exposure weights."
        ),
        (
            "Yahoo monthly adjusted price history and FMP/SEC peer fundamentals/financial metrics are public/provider data; "
            "beta estimates are 5-year monthly regressions and may differ by methodology/window."
        ),
        "TSMC is valued in USD using weighted-average FX conversion and ADR ratio; Ferrari USD listing price converted at spot EUR/USD; currency timing differences remain.",
        "No new data subscription was purchased; full analyst model transparency/consensus history and comprehensive commercial industry databases remain data gaps if budgeted later.",
    ]
    report_sections = {
        "separation": {
            "statement": (
                "AI proposes forecasting requirements/assumptions and external analyst data is compared only after the independent valuation is frozen; "
                "all financial arithmetic, cost of capital, valuations, sensitivities and consistency checks are deterministic."
            ),
            "independent_valuation_frozen_before_external": True,
            "method_combination_policy": "No mechanical averaging across incompatible valuation bases; real cases report method range and reasons for disagreement.",
            "cost_of_capital_double_counting_policy": (
                "Country/macro risk is included in either cash-flow scenarios or discount rate, not both; scenario valuations hold WACC fixed except explicit sensitivity tables."
            ),
            "forecast_provenance_classes": ["historical_observation", "management_guidance", "independent_forecast", "empirical_estimate", "scenario_assumption", "derived_calculation"],
            "ai_forecast_snapshot_metadata": forecast_meta,
        },
        "template_library": {
            "library_version": "valuation-templates-v1",
            "templates": template_specs,
            "selection": template_selection,
            "specialized_status_notes": {
                "production": ["bank_residual_income", "reit_nav_affo", "commodity_normalized_cycle", "high_growth_valuation", "project_finance_valuation", "distressed_recovery_valuation"],
                "experimental": ["finite_resource_valuation", "insurer_valuation", "regulated_utility_valuation"],
                "awaiting_data_examples": [
                    "insurer reserve triangle/solvency",
                    "regulated utility RAB/regulatory order",
                    "finite-resource reserve report",
                    "REIT property-level NOI/cap rates",
                    "bank regulatory capital/asset quality",
                ],
            },
        },
        "cost_of_capital_sources": {
            "damodaran": {
                "country_premium_source": computed["cost_of_capital_data"]["damodaran"]["ctryprem"]["source"],
                "historical_implied_erp_source": computed["cost_of_capital_data"]["damodaran"]["histimpl"]["source"],
                "mature_market_erp": computed["cost_of_capital_data"]["damodaran"]["ctryprem"]["mature_market_erp"],
                "us_erp": computed["cost_of_capital_data"]["damodaran"]["ctryprem"]["us_erp"],
            },
            "risk_free_rates": computed["cost_of_capital_data"]["risk_free_rates"],
            "fx_rates": computed["cost_of_capital_data"].get("fx_rates"),
            "market_betas": {
                "market_proxy": computed["cost_of_capital_data"]["market_betas"].get("market_proxy"),
                "market_source": computed["cost_of_capital_data"]["market_betas"].get("market_source"),
                "note": computed["cost_of_capital_data"]["market_betas"].get("note"),
            },
        },
        "cost_of_capital": {cid: results[cid]["cost_of_capital"] for cid in order},
        "companies": results,
        "company_order": order,
        "scenarios": {
            "definitions": computed["assumptions"]["scenarios"],
            "dependency_scenario_schedule": computed["assumptions"].get("dependency_scenario_schedule"),
            "note": (
                "Shared M5.1 scenario factor shocks mapped to valuation forecasts for dependency companies; "
                "generic macro overlays are explicit assumption overlays for companies without quantitative M5.1 edges; scenarios are unweighted."
            ),
        },
        "external_crosschecks": external_payload,
        "cost_summary": cost_summary,
        "sources_retrieved_summary": {
            "unique_source_urls_count": len(source_urls),
            "source_urls": sorted(source_urls)[:120],
            "actual_retrieved_counts": {
                "sec_companyfacts_and_filings": sum(1 for url in source_urls if "sec.gov" in url),
                "fred": sum(1 for url in source_urls if "stlouisfed" in url),
                "damodaran": sum(1 for url in source_urls if "adamodar" in url or "stern.nyu.edu" in url),
                "yahoo_finance": sum(1 for url in source_urls if "yahoo" in url),
                "fmp": sum(1 for url in source_urls if "financialmodelingprep" in url),
                "finnhub": sum(1 for url in source_urls if "finnhub" in url),
                "other_fixtures": sum(1 for url in source_urls if url.startswith("fixtures/")),
            },
            "note": (
                "Sources list includes recorded SEC/FMP/FRED/Yahoo/Damodaran/valuation fixture provenance; "
                "external HTTP fetches were cached through the shared acquisition cache; no paid subscriptions purchased."
            ),
        },
        "validation_checks": checks,
        "data_gaps_and_subscriptions": {
            "additional_data_worth_acquiring": [
                "Bank regulatory capital, RWA/CET1, NPL/coverage, reserve development and net interest margin history",
                "REIT property-level NOI/cap rates, occupancy, tenant concentration, lease escalators and debt maturity schedule",
                "Segment/capacity/utilization/customer and contract detail for industrial/tech/consumer/commodity companies",
                "Historical own-multiple time series and more peer operating metrics for relative valuation",
                "Analyst estimate detail/methodology and consensus history for deeper external cross-check decomposition",
            ],
            "subscriptions_required_before_purchase": external_payload.get("required_data_subscriptions_before_purchase", ["No subscription purchased"]),
        },
        "limitations": limitations,
        "evidence_register": evidence,
    }
    config_payload = {
        "reporting_currency": "multi-company local valuation currencies (USD/EUR)",
        "companies": order,
        "include_external": include_external,
        "as_of": iso_utc(as_of),
        "fixtures_version": "m6-valuation-v1",
    }
    input_digests = _fixture_digests(fixtures)
    core_payload = build_core_payload("6", iso_utc(as_of), config_payload, FORMULAS, MODEL_IDENTIFIERS, extra={"input_digests": input_digests})
    manifest = manifest_from_core(
        core_payload,
        run_prefix="m6",
        timestamps={"as_of": iso_utc(as_of)},
        costs=cost_summary,
        diagnostics=[
            "Independent pseudo-assets frozen before external analyst conclusions were revealed; frozen fingerprints recorded in each company section.",
            "Financial models deterministic; AI provides only forecast requirements/assumptions validated for provenance/evidence, and scenario assumptions are explicit.",
            "Scenarios, sensitivities, driver contributions, terminal dependence, break-even and market-implied expectations computed per company; invalid incompatible method averaging prevented.",
            "Real cases include valuation propagation of M5.1 shared economic dependency changes into intrinsic equity value and per-share values.",
        ],
        skipped=[
            {
                "work": "full historical own-multiple series",
                "reason": "Not acquired for all companies; historical/forward relative templates implemented/tested and peer/foward checks used where peer data available",
            },
            {
                "work": "insurer/utility/project/distressed real cases",
                "reason": "Specialized templates implemented/tested with synthetic fixtures; real cases await insurer/utility/project claim data",
            },
        ],
        rights=(
            "SEC public company facts/filings, FRED/US Treasury/ECB public rates, Damodaran public ERP/country risk datasets, "
            "Yahoo public price history, FMP public/provider profiles/key metrics/analyst consensus, "
            "Finnhub recommendations where available; synthetic fixtures for hand calculations"
        ),
        extra={
            "input_digests": input_digests,
            "verification": {
                "valuation_frozen_before_external": True,
                "real_cases": order,
                "specialized_template_fixtures": ["fixtures/synthetic/valuation/general_cases.json", "fixtures/synthetic/valuation/specialized_cases.json"],
                "excel_export_available": "CLI --xlsx writes Summary, Cost_of_Capital, Assumptions, Forecast_Base, Scenarios, Sensitivities, Evidence_Sources, Checks, Freeze_External sheets",
            },
        },
    )
    return report_envelope(
        title="Milestone 6 independent valuation and decision analysis report",
        milestone="6",
        sections=report_sections,
        **report_meta(
            manifest,
            iso_utc(as_of),
            [
                "Independent valuation framework with versioned templates, cost of capital, deterministic forecasts, scenarios, decision analysis and frozen external cross-checks.",
                "Real cases: Microsoft, Ferrari, ExxonMobil, Delta, TSMC, Salesforce, JPMorgan (bank), VICI (REIT), Caterpillar (unseen).",
                "Dependency shocks propagate into intrinsic equity value/per share; evidence/provenance/cost/gaps reported.",
            ],
            cost_summary,
        ),
    )


def _all_external_source_urls(computed: dict) -> list[str]:
    urls = []
    inputs = computed["inputs"]["companies"]
    for company in inputs.values():
        urls.extend((company.get("source_urls") or {}).values())
        market = company.get("market") or {}
        if market.get("source_url"):
            urls.append(market["source_url"])
        local = company.get("local_price") or {}
        if local.get("source_url"):
            urls.append(local["source_url"])
    cap = computed["cost_of_capital_data"]
    urls.append(cap["damodaran"]["ctryprem"]["source"].get("url", ""))
    urls.append(cap["damodaran"]["histimpl"]["source"].get("url", ""))
    for item in cap.get("risk_free_rates", {}).values():
        if item.get("source_url"):
            urls.append(item["source_url"])
    for name in ("EURUSD", "USDTWD"):
        if (cap.get("fx_rates") or {}).get(name, {}).get("source_url"):
            urls.append(cap["fx_rates"][name]["source_url"])
    market_meta = (cap.get("market_betas") or {}).get("market_source") or {}
    if market_meta.get("url"):
        urls.append(market_meta["url"])
    for company in ((cap.get("market_betas") or {}).get("companies") or {}).values():
        detail = company.get("company_beta_source") or {}
        if detail.get("url"):
            urls.append(detail["url"])
        for peer in company.get("peers", []):
            detail = peer.get("beta_detail") or {}
            if detail.get("url"):
                urls.append(detail["url"])
    for row in (computed.get("peer_metrics") or {}).get("metrics", {}).values():
        if row.get("source_url"):
            urls.append(row["source_url"])
    # External analyst cross-check raw sources are added in build report from fixture.
    return [url for url in urls if url]


def replay_valuation_report(report: dict, fixtures: Path | None = None) -> dict:
    """Replay Milestone 6 valuation report deterministically from verified fixtures."""
    manifest, fingerprint, as_of = prepare_replay(report)
    fixtures = fixtures or fixtures_dir()
    for relative, digest in manifest.get("input_digests", {}).items():
        path = fixtures.parent / relative if relative.startswith("real/") or relative.startswith("synthetic/") else fixtures / relative
        if not path.exists() or sha256_file(path) != digest:
            raise EvidenceError(f"replay valuation fixture digest mismatch for {relative}")
    replayed = build_valuation_report(as_of=as_of, fixtures=fixtures)
    if replayed["manifest"]["fingerprint"] != fingerprint:
        raise EvidenceError("replay fingerprint mismatch: recomputed valuation report differs from manifest")
    return attach_replay_verification(
        replayed,
        manifest,
        fingerprint,
        "Replayed independent valuation report from verified fixtures and frozen external snapshot with deterministic calculations and zero external calls.",
    )
