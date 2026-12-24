"""Reusable valuation helpers: peer/relative methods, sensitivity and consistency support, assumption overlay."""

from __future__ import annotations

import copy

from ..artifacts import iso_utc
from .consistency import (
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
from .forecasting import OPERATING_FORECAST_METRICS, validate_ai_forecast_proposal
from .general import peer_valuation
from .inputs import apply_capex_accounting_correction
from .metrics import classify_metric


def _ps_from_ev(enterprise_value: float, claims: dict) -> float:
    """Convert enterprise value to per-share equity value after all claims."""
    equity = (
        float(enterprise_value)
        + float(claims.get("excess_cash", 0.0))
        + float(claims.get("nonoperating_assets", 0.0))
        - float(claims.get("total_debt", 0.0))
        - float(claims.get("leases", 0.0))
        - float(claims.get("minority_interest", 0.0))
        - float(claims.get("preferred_stock", 0.0))
        - float(claims.get("other_claims", 0.0))
    )
    return equity / float(claims["diluted_shares"])


def select_adjustment_lines(lines: dict) -> dict:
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


def reconcile_overlay_against_schedule(overlay: dict, schedule: dict | None) -> tuple[dict, dict]:
    """Mechanism-level reconciliation of a generic macro overlay against a dependency schedule.

    The generic overlay is a labeled macro *assumption* expressed as revenue-growth and margin shifts;
    the dependency schedule is line-level researched dollar transmission. This reconciles per financial
    line so independent economic mechanisms are both preserved and only genuinely overlapping lines are
    de-duplicated. No aggregate materiality threshold is used: whenever the researched dependency
    schedule evidences a line it is authoritative for that line (evidence beats a labeled assumption),
    while the overlay is retained on every line the dependency does not touch. Independent mechanisms
    (e.g. a macro margin move plus a researched demand revenue move) therefore both survive; opposing
    signs on the same line are preserved because both channels are combined in the forecast.

    Returns ``(reconciled_overlay, meta)`` where ``meta`` describes the overlap resolution.
    """
    overlay = overlay or {}
    dep_lines = []
    for line_key, line_val in ((schedule or {}).get("lines") or {}).items():
        if not isinstance(line_val, dict):
            continue
        values = line_val.get("values")
        has_values = values is not None and any(abs(float(v)) > 1e-12 for v in (values or []))
        has_delta = not has_values and abs(float(line_val.get("year1_annual_delta") or 0.0)) > 1e-12
        if has_values or has_delta:
            dep_lines.append(str(line_key).lower())
    overlay_revenue_overlaps = any("revenue" in ln for ln in dep_lines) and ("revenue_growth_shift_y1" in overlay or "revenue_growth_shift_y2" in overlay)
    overlay_margin_overlaps = any(any(tag in ln for tag in ("ebit", "operating_income", "net_income", "earnings", "income")) for ln in dep_lines) and (
        "margin_shift_y1" in overlay or "margin_shift_y2" in overlay
    )
    reconciled = dict(overlay)
    if overlay_revenue_overlaps:
        reconciled.pop("revenue_growth_shift_y1", None)
        reconciled.pop("revenue_growth_shift_y2", None)
    if overlay_margin_overlaps:
        reconciled.pop("margin_shift_y1", None)
        reconciled.pop("margin_shift_y2", None)
    if overlay_revenue_overlaps and overlay_margin_overlaps:
        resolution = "same-line overlap: dependency owns revenue and margin lines; overlay suppressed on both"
    elif overlay_revenue_overlaps:
        resolution = "partial overlap on revenue: dependency authoritative for revenue, overlay margin retained"
    elif overlay_margin_overlaps:
        resolution = "partial overlap on margin: dependency authoritative for margin/earnings, overlay revenue retained"
    else:
        resolution = "independent mechanisms: overlay and dependency affect disjoint lines; both retained"
    meta = {
        "overlay_revenue_overlap": bool(overlay_revenue_overlaps),
        "overlay_margin_overlap": bool(overlay_margin_overlaps),
        "dependency_lines": dep_lines,
        "overlap_resolution": resolution,
        "overlay_channels_retained": sorted(reconciled),
    }
    return reconciled, meta


def _with_generic_overlay(assumptions_rows: list[dict], overlay: dict, scenario_id: str, description: str, horizon: int) -> tuple[list[dict], list[dict]]:
    """Apply an explicit generic macro overlay to forecast assumptions and return applied overrides."""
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


def claims_with_modeled_dilution(claims: dict, forecast: dict) -> dict:
    """Apply denominator dilution only when explicit SBC addback + share roll-forward policy is active."""
    treatment = (forecast or {}).get("sbc_treatment") or {}
    if not treatment.get("sbc_added_back_to_fcff"):
        return claims
    factor = 1.0
    for row in (forecast or {}).get("rows", []):
        factor *= 1.0 + float(row.get("share_dilution_pct", 0.0) or 0.0)
    if factor <= 1.0:
        return claims
    adjusted = dict(claims)
    adjusted["diluted_shares"] = float(claims["diluted_shares"]) * factor
    adjusted["dilution_share_factor"] = factor
    adjusted["dilution_note"] = "SBC added back to FCFF and terminal/equity value divided by cumulative modeled share count growth."
    return adjusted


def peer_method_for_company(  # pylint: disable=too-many-arguments
    profile: dict,
    forecast: dict,
    cost_cap: dict,
    peer_metrics: dict,
) -> dict | None:
    """Build a peer relative valuation and refuse consensus multiples below three credible peers."""
    available = peer_metrics.get("metrics", {})
    peer_tickers = [item["peer"] for item in (cost_cap.get("bottom_up_beta") or {}).get("peers", [])]
    if not peer_tickers:
        # Discovery may select credible peers even when peer beta acquisition is unavailable;
        # peer relative valuation still uses the independently discovered peer set.
        peer_tickers = list(available.keys())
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
    warnings = result["warnings"] + [f"excluded_peer:{item['peer']}:{item['reason']}" for item in excluded]
    base = {
        "template_id": "peer_valuation",
        "template_version": "1.0.0",
        "status": "production",
        "currency": profile["valuation_currency"],
        "unit": profile["unit"],
        "calculations": {"peer_valuation": result, "excluded_peers": excluded, "forward_ebitda": forward_ebitda, "credible_peer_count": len(peers)},
        "warnings": warnings,
        "evidence_ids": [f"PEER_MULTIPLE_{peer['name']}" for peer in peers],
        "confidence": "low",
        "limitations": result["limitations"],
    }
    if len(peers) < 3:
        return {
            **base,
            "applicable": False,
            "outputs": {},
            "refusal_reasons": [f"fewer_than_3_credible_peers:{len(peers)}; per-peer comparisons shown but no consensus multiple valuation accepted"],
            "warnings": [*warnings, "peer_valuation_refused_fewer_than_3_credible_peers"],
        }
    median_ev = result["implied_value_median"]
    low_ev, high_ev = result["implied_value_range"]
    return {
        **base,
        "applicable": True,
        "outputs": {
            "enterprise_value": median_ev,
            "enterprise_value_range": [low_ev, high_ev],
            "equity_value": _ps_from_ev(median_ev, profile["claims"]) * profile["shares"],
            "value_per_share": _ps_from_ev(median_ev, profile["claims"]),
            "value_per_share_range": [_ps_from_ev(low_ev, profile["claims"]), _ps_from_ev(high_ev, profile["claims"])],
        },
        "confidence": "medium",
    }


def consistency_checks_for_forecast(  # pylint: disable=too-many-arguments
    profile: dict,
    forecast: dict,
    base_assumptions: dict,
    cost_cap: dict,
    assumptions_fixture: dict,
    *,
    cash_tax_rate: float = 0.21,
    nominal_growth_ceiling: float = 0.055,
) -> list[dict]:
    """Run deterministic forecast, claim, SBC and terminal consistency checks."""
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
    checks.extend(check_cash_taxes(rows, statutory_tax_rate=float(base_assumptions.get("cash_tax_rate", [cash_tax_rate])[0])))
    sbc_added_back = bool(forecast.get("sbc_treatment", {}).get("sbc_added_back_to_fcff"))
    if sbc_added_back:
        dilution_path = [profile["shares"]]
        for row in rows:
            dilution_path.append(dilution_path[-1] * (1.0 + float(row.get("share_dilution_pct", 0.0))))
        dilution_path = dilution_path[1:]
    else:
        # SBC is expensed and share issuance/repurchase financing is not modeled; hold the
        # observed share count constant for consistency with that policy.
        dilution_path = [profile["shares"]] * len(rows)
    checks.extend(
        check_sbc_dilution(
            sbc_amount=float(rows[0].get("sbc", 0.0)),
            diluted_shares_path=dilution_path,
            starting_diluted_shares=profile["shares"],
            sbc_added_back_to_fcff=sbc_added_back,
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
            nominal_growth_ceiling=nominal_growth_ceiling,
        )
    )
    checks.extend(check_currency_inflation(cashflow_currency=profile["valuation_currency"], discount_currency=cost_cap["currency"], nominally_consistent=True))
    return checks


def assumption_map_first_tax(assumptions: list[dict], *, cash_tax_rate: float = 0.21) -> float:
    """Return the first forecast-year cash tax rate, defaulting to 21% if absent."""
    for row in assumptions:
        if row.get("metric") == "cash_tax_rate":
            return float(row["values"][0]) if row.get("values") else cash_tax_rate
    return cash_tax_rate


def normalized_terminal_fcff(rows: list[dict], growth: float, *, terminal_margin: float | None, terminal_roi: float, tax_rate: float) -> float | None:
    """Normalized terminal FCFF from mature margin/ROIC so elevated explicit-period capex does not depress terminal value."""
    if not rows or terminal_roi <= 0 or growth >= terminal_roi:
        return None
    last = rows[-1]
    revenue = float(last.get("adjusted_revenue", last.get("revenue", 0.0)))
    margin = float(terminal_margin) if terminal_margin is not None else float(last.get("ebit_margin", 0.0))
    if revenue <= 0 or margin <= 0:
        return None
    tax = float(last.get("cash_tax_rate", tax_rate))
    # Year-N normalized FCFF: DCF applies the single (1+g) growth step in the Gordon terminal value.
    terminal_nopat = revenue * margin * (1.0 - tax)
    reinvestment_rate = growth / terminal_roi
    value = terminal_nopat * (1.0 - reinvestment_rate)
    return value if value > 0 else None


# Normalized terminal cash flow uses mature margin/ROIC; pass explicitly to DCF calls.


def build_base_assumptions(
    fallback: dict,
    snapshot_response: dict | None,
    *,
    horizon: int,
    evidence_by_id: dict[str, dict],
    profile: dict | None = None,
) -> tuple[list[dict], dict]:
    """Overlay validated AI assumptions on deterministic fallback anchors and apply accounting corrections."""
    rows: dict[str, dict] = {}
    for metric, values in fallback["assumptions"].items():
        if metric not in OPERATING_FORECAST_METRICS:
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
    ordered = [rows[metric] for metric in sorted(rows)]
    corrections = []
    if profile is not None and rows:
        ordered, corrections = apply_capex_accounting_correction(ordered, profile, horizon)
        if corrections:
            ai_validation["accounting_corrections"] = corrections
            ai_validation["warnings"] = list(ai_validation.get("warnings", [])) + [f"capex_accounting_correction:scaled_tangible_basis_by_{item['scale']:.3f}x" for item in corrections]
    return ordered, ai_validation


def build_frozen_valuation_payload(profile: dict, valuation: dict, as_of, *, include_refused_methods: bool = True) -> dict:
    """Canonical payload frozen before external cross-check; optionally include refused methods for audit."""
    methods = valuation.get("methods", []) if include_refused_methods else [m for m in valuation.get("methods", []) if m.get("applicable", True)]
    return {
        "company_id": profile.get("company_id"),
        "ticker": profile["ticker"],
        "company": profile["name"],
        "valuation_currency": profile["valuation_currency"],
        "base_value_per_share": valuation["base_value_per_share"],
        "base_equity_value": valuation.get("base_equity_value"),
        "market_price": profile["price"],
        "base_upside_downside_pct": valuation["base_upside_downside_pct"],
        "scenario_values": {sid: row.get("value_per_share") for sid, row in valuation.get("scenarios", {}).items() if row.get("value_per_share") is not None},
        "method_values": [{"template_id": method["template_id"], "value_per_share": (method.get("outputs") or {}).get("value_per_share")} for method in methods],
        "as_of": iso_utc(as_of),
    }
