"""Claim-bound reliability and confidence/uncertainty assessment for generic analysis."""

# ruff: noqa: E501
# pylint: disable=line-too-long

from __future__ import annotations

import math


def _compute_claim_bounds(profile: dict, peers: dict, stale_metrics: dict, valuation: dict) -> dict:
    claims = profile["claims"]
    unresolved = list(claims.get("unresolved_claims", []))
    peer_rows = [row for row in (peers.get("peer_metrics") or {}).values() if row.get("included") and row.get("revenue_m")]
    revenue = float((profile.get("actuals") or {}).get("revenue") or 0.0)
    rate = float(profile.get("reporting_to_valuation_rate") or 1.0)
    stale_key_map = {
        "lease_claim": ("lease_liabilities", "operating_lease_liabilities", "finance_lease_liabilities"),
        "minority_interest": ("minority_interest",),
        "preferred_stock": ("preferred_stock",),
        "short_term_investments": ("short_term_investments",),
        "finance_lease_liabilities": ("finance_lease_liabilities",),
    }

    # A missing peer field must NOT be read as a reported zero (that would fabricate a zero bound).
    # Each lambda returns None unless the underlying value is explicitly present and numeric.
    def _ratio(peer: dict, field: str):
        value = peer.get(field)
        if value is None or not peer.get("revenue_m"):
            return None
        try:
            return float(value) / float(peer["revenue_m"])
        except (TypeError, ValueError):
            return None

    peer_ratio_map = {
        "lease_claim": lambda peer: _ratio(peer, "leases_m"),
        "finance_lease_liabilities": lambda peer: _ratio(peer, "leases_m"),
        "minority_interest": lambda peer: _ratio(peer, "minority_m"),
        "preferred_stock": lambda peer: _ratio(peer, "preferred_m"),
        "short_term_investments": lambda peer: _ratio(peer, "short_term_investments_m"),
    }
    valuation_currency = str(valuation.get("valuation_currency") or valuation.get("currency") or profile.get("valuation_currency") or "").strip() or None
    scale_unit = str(valuation.get("unit") or (f"{valuation_currency}_m" if valuation_currency else "")).strip() or None
    claim_bounds = []
    asset_bounds = []
    unbounded = []
    for key in unresolved:
        if key == "operating_lease_liabilities":
            claim_bounds.append(
                {
                    "item": key,
                    "bound": 0.0,
                    "basis": "US GAAP operating lease remains operating expense; not an EV claim",
                    "status": "not_a_claim",
                    "method": "not_a_claim_bound",
                    "role": "claim",
                    "currency": valuation_currency,
                    "unit": scale_unit,
                }
            )
            continue
        is_asset = key in {"short_term_investments", "nonoperating_assets"}
        stale_value = None
        stale_source = None
        for stale_key in stale_key_map.get(key, (key,)):
            if stale_key in stale_metrics and stale_metrics[stale_key].get("value_m") is not None:
                stale_value = float(stale_metrics[stale_key]["value_m"]) / rate
                stale_source = f"stale_metric:{stale_key}:{stale_metrics[stale_key].get('period_end')}"
                break
        peer_values = []
        if key in peer_ratio_map and peer_rows:
            for peer in peer_rows:
                ratio = peer_ratio_map[key](peer)
                if ratio is not None:
                    peer_values.append(float(ratio))
        peer_values = []
        peer_reports_field = 0
        for peer in peer_rows:
            ratio_fn = peer_ratio_map.get(key)
            if ratio_fn is None:
                continue
            ratio = ratio_fn(peer)
            if ratio is not None:
                peer_reports_field += 1
                peer_values.append(float(ratio))
        if peer_values:
            ordered_ratios = sorted(peer_values)
            p75 = ordered_ratios[min(len(ordered_ratios) - 1, int(0.75 * (len(ordered_ratios) - 1) + 0.5))]
            # Peer ratios are dimensionless and company revenue is in reporting currency; convert
            # the bound into the valuation currency with the same reporting->valuation rate used
            # for stale observations so bounds, base equity and per-share ranges share one scale.
            bound = (p75 * revenue * 1.25) / rate if rate and rate > 0 else None
            if bound > 0:
                basis = f"peer 75th-percentile {key} ratio {p75:.2%} of revenue x company revenue x 1.25 conservatism; peer count {len(peer_values)}"
                method = "peer_ratio_bound"
            else:
                basis = f"all {peer_reports_field} comparable peers that report {key} report an explicit zero; peer-evidence zero bound"
                method = "peer_explicit_zero_bound"
        else:
            # A stale historical observation is not an upper bound without positive evidence that
            # it still bounds the current claim; never label it a conservative bound. Missing stays
            # unresolved rather than becoming a zero bound.
            bound = None
            if stale_value is not None:
                basis = (
                    f"stale observation ({stale_source}) retained as historical evidence only; no positive evidence it bounds the "
                    f"current {key} claim and no peer observation available, therefore unresolved"
                )
            else:
                basis = "no stale observation and no peer explicitly reports this item; unresolved (missing != zero)"
            method = "unbounded"
        record = {
            "item": key,
            "bound": bound,
            "basis": basis,
            "method": method,
            "role": "asset" if is_asset else "claim",
            "currency": valuation_currency,
            "unit": scale_unit,
            "stale_observation": {"source": stale_source, "value": stale_value} if stale_value is not None else None,
            "direction_evidence": "not_used_stale_value_has_no_established_upper_bound_direction" if stale_value is not None and bound is None else None,
        }
        if bound is None:
            unbounded.append(record)
        elif is_asset:
            record["bound"] = max(0.0, float(bound))
            asset_bounds.append(record)
        else:
            record["bound"] = max(0.0, float(bound))
            claim_bounds.append(record)
    total_claim_bound = sum(max(0.0, float(row["bound"] or 0.0)) for row in claim_bounds)
    total_asset_bound = sum(max(0.0, float(row["bound"] or 0.0)) for row in asset_bounds)
    shares_raw = profile.get("shares")
    shares = float(shares_raw) if shares_raw is not None and math.isfinite(float(shares_raw)) and float(shares_raw) > 0 else None
    base_equity_raw = valuation.get("base_equity_value")
    base_equity = float(base_equity_raw) if base_equity_raw is not None and math.isfinite(float(base_equity_raw)) else None
    if base_equity is None and shares is not None:
        base_equity = float(valuation.get("base_value_per_share") or 0.0) * shares
    materiality_assessed = bool(base_equity is not None and math.isfinite(base_equity) and base_equity > 0)
    if materiality_assessed:
        low_equity = base_equity - total_claim_bound
        high_equity = base_equity + total_asset_bound
        low_ps = low_equity / shares if shares is not None else None
        high_ps = high_equity / shares if shares is not None else None
        material_bound = abs(total_claim_bound) > max(1e-6, 0.15 * abs(base_equity))
    else:
        # Missing materiality inputs must not imply immateriality: keep order-safe placeholders
        # that the eligibility validator rejects, and flag materiality explicitly unassessed.
        low_equity = None
        high_equity = None
        low_ps = None
        high_ps = None
        material_bound = True
    refusal = bool(unbounded)
    return {
        "unresolved_items": unresolved,
        "claim_bounds": claim_bounds,
        "asset_bounds": asset_bounds,
        "unbounded_items": unbounded,
        "total_claim_bound": total_claim_bound,
        "total_asset_bound": total_asset_bound,
        "base_equity_value": base_equity,
        "low_equity_value": low_equity,
        "high_equity_value": high_equity,
        "low_value_per_share": low_ps,
        "high_value_per_share": high_ps,
        "shares": shares,
        "shares_evidence": shares is not None,
        "currency": valuation_currency,
        "unit": scale_unit,
        "scale": "millions",
        "materiality_assessed": materiality_assessed,
        "materiality_threshold": 0.15,
        "materiality_basis": "total absolute claim bound vs 15% of base equity value",
        "claim_bounds_material": material_bound,
        "point_estimate_refused": refusal,
        "refusal_reasons": [f"unbounded_claim:{item['item']}" for item in unbounded] if refusal else [],
        "method": "Unresolved optional/senior claims assumed zero in reported analytic point value; bounded range deducts peer-derived upper bounds or explicit zero bounds only (stale observations are never treated as conservative bounds) and adds bounded omitted investment assets; unbounded items trigger refusal.",
    }


def _confidence_and_uncertainty(  # pylint: disable=too-many-branches,too-many-statements,unused-argument
    *,
    profile: dict,
    financial_package: dict,
    research: dict,
    peers: dict,
    dependencies: dict,
    valuation: dict,
    economic_validation: dict,
    adversarial: dict,
    claims_bounds: dict,
    stability: dict | None,
    market: dict,
    redflag_consequences: dict | None = None,
    translation_treatment: dict | None = None,
) -> dict:
    if translation_treatment is None:
        from .translation import assess_translation_treatment  # pylint: disable=import-outside-toplevel

        translation_treatment = assess_translation_treatment(
            identity=profile.get("identity") if isinstance(profile.get("identity"), dict) else None,
            market=market,
            financial_package=financial_package,
            valuation=valuation,
            profile=profile,
        )
    fq = financial_package.get("financial_data_quality") or {}
    data_score = 100.0
    data_issues = []
    data_score -= 4.0 * min(5, fq.get("missing_metric_count", 0))
    data_score -= 4.0 * min(4, fq.get("stale_metric_count", 0))
    if (fq.get("annual_reconciliation") or {}).get("warnings"):
        data_score -= 8.0
        data_issues.append("annual/SEC-FMP reconciliation warnings")
    if not (fq.get("interim_reconciliation") or {}).get("available"):
        data_score -= 10.0
        data_issues.append("interim quarterly numeric statements unavailable")
    elif (fq.get("interim_reconciliation") or {}).get("ttm_supersedes_annual"):
        data_issues.append("valuation uses TTM income with annual cash-flow ratios")
    if claims_bounds.get("unresolved_items"):
        data_score -= min(20.0, 5.0 * len(claims_bounds["unresolved_items"]))
        data_issues.append(f"{len(claims_bounds['unresolved_items'])} unresolved claim/bridge items bounded/assumed")
    if claims_bounds.get("point_estimate_refused"):
        data_score -= 35.0
        data_issues.append("point estimate refused due to unbounded claim")
    if claims_bounds.get("claim_bounds_material"):
        data_score -= 12.0
        data_issues.append(f"bounded unresolved claims are material ({claims_bounds.get('total_claim_bound', 0):,.1f} valuation-currency million)")
    model_score_beta_penalty = 6.0 if (market.get("beta_detail") or {}).get("status") == "computed_short_window_provider_limited" else 0.0
    if translation_treatment.get("fx", {}).get("required") and not translation_treatment.get("fx", {}).get("verified"):
        data_score -= 10.0
        data_issues.append("FX translation approximated")
    if translation_treatment.get("instrument", {}).get("is_depositary_receipt") and not translation_treatment.get("share_ratio", {}).get("verified"):
        data_score -= 8.0
        data_issues.append("ADS ratio estimate low confidence")
    if fq.get("subsequent_filings"):
        data_issues.append(f"{len(fq['subsequent_filings'])} subsequent filings captured")
    data_score = max(0.0, min(100.0, data_score))

    model_score = 100.0
    model_issues = []
    terminal_share = (valuation.get("terminal_value_dependence") or {}).get("terminal_value_share") or 0.0
    if terminal_share:
        penalty = max(0.0, (terminal_share - 0.65) * 100.0)
        model_score -= min(25.0, penalty)
        if terminal_share > 0.75:
            model_issues.append(f"terminal value {terminal_share:.0%} of EV")
    if economic_validation.get("material_departures"):
        count = len(economic_validation["material_departures"])
        model_score -= min(20.0, 5.0 * count)
        model_issues.append(f"{count} material forecast departures from history/peers")
    if economic_validation.get("revisions"):
        model_score -= min(15.0, 5.0 * len(economic_validation["revisions"]))
        model_issues.append(f"{len(economic_validation['revisions'])} forecasts revised/rejected by economic validation")
    high_challenges = [c for c in adversarial.get("material_challenges", []) if str(c.get("severity", "")).lower() == "high"]
    if high_challenges:
        model_score -= min(20.0, 7.0 * len(high_challenges))
        model_issues.append(f"{len(high_challenges)} high-severity adversarial challenges")
    if adversarial.get("verdict") in {"challenged", "insufficient_evidence"}:
        model_score -= 8.0
        model_issues.append(f"adversarial verdict: {adversarial.get('verdict')}")
    if not peers.get("baskets") or not any(basket.get("adequate") for basket in (peers.get("baskets") or {}).values()):
        model_score -= 10.0
        model_issues.append("inadequate peer sample")
    if dependencies.get("coverage", {}).get("quantitative_edges", 0) == 0:
        model_score -= 8.0
        model_issues.append("no quantitatively integrated dependency edges")
    if stability and stability.get("material_instability_detected"):
        model_score -= 15.0
        model_issues.append(f"AI generation instability: {', '.join(stability.get('material_unstable_metrics', []))}")
    if stability and (stability.get("primary_comparison") or {}).get("within_observed_range") is False:
        model_score -= 10.0
        model_issues.append("primary AI valuation lies outside the five-run independent generation range; evidence-based reconciliation required")
    model_score -= model_score_beta_penalty
    if model_score_beta_penalty:
        model_issues.append("short-window fallback beta used (FMP beta unavailable)")
    model_score = max(0.0, min(100.0, model_score))

    business_score = 100.0
    business_issues = []
    capex_ratio = ((research.get("financial_position") or {}).get("metrics") or {}).get("capex_intensity")
    if redflag_consequences is None and capex_ratio is not None and capex_ratio > 0.20:
        business_score -= 15.0
        business_issues.append(f"capital intensity {capex_ratio:.0%} of revenue")
    if redflag_consequences is None:
        business_issues.append("advanced red-flag assessment unavailable; legacy flags are not scored")
    else:
        causes = set(redflag_consequences.get("reduced_confidence_causes") or [])
        critical = set(redflag_consequences.get("critical_causes") or [])
        # Five points per noncritical cause, ten per critical cause; cap at 40.
        # Critical causes are included even if absent from the reduced-confidence list.
        penalty = min(40.0, 5.0 * len(causes - critical) + 10.0 * len(critical))
        business_score -= penalty
        if penalty:
            business_issues.append(f"advanced red-flag causes: {', '.join(sorted(causes | critical))} (penalty {penalty:g}, capped at 40)")
    sector = str(market.get("sector") or "").lower()
    if any(term in sector for term in ("energy", "materials", "semiconductor", "auto")):
        business_score -= 8.0
        business_issues.append(f"cyclical/regulatory sector exposure: {market.get('sector')}")
    # Coverage-aware business risk: an issuer whose business/governance risk categories are largely
    # unassessed must never read as low risk. The score is capped by the assessed fraction and the label
    # is downgraded to reflect insufficient evidence rather than a clean bill of health.
    coverage = (redflag_consequences or {}).get("coverage") or {}
    assessed_fraction = coverage.get("assessed_fraction")
    coverage_label = "insufficient_evidence"
    if isinstance(assessed_fraction, (int, float)):
        coverage_cap = 100.0 * float(assessed_fraction) + 25.0  # e.g. 31% assessed -> cap ~56
        if business_score > coverage_cap:
            business_score = coverage_cap
            business_issues.append(f"business risk capped at {coverage_cap:.0f} because only {assessed_fraction:.0%} of risk categories were assessed")
        if assessed_fraction < 0.5:
            coverage_label = "insufficient_evidence"
        elif assessed_fraction < 0.75:
            coverage_label = "partially_assessed"
        else:
            coverage_label = "assessed"
            coverage_cap = 100.0
    business_score = max(0.0, min(100.0, business_score))

    overall = round(0.35 * data_score + 0.40 * model_score + 0.25 * business_score, 1)
    confidence_label = "high" if overall >= 75 else ("medium" if overall >= 50 else "low")
    if claims_bounds.get("point_estimate_refused"):
        confidence_label = "refused"
    drivers = []
    for row in (valuation.get("driver_contributions") or {}).get("drivers", []):
        drivers.append({"input": row.get("driver"), "value_change_per_share": row.get("value_change"), "sensitivity": row.get("sensitivity")})
    drivers.sort(key=lambda row: abs(float(row.get("value_change_per_share") or 0.0)), reverse=True)
    return {
        "overall_score_0_100": overall,
        "confidence_label": confidence_label,
        "category_assessment": {
            "financial_data_quality": {"score": round(data_score, 1), "label": "high" if data_score >= 75 else "medium" if data_score >= 50 else "low", "issues": data_issues},
            "model_uncertainty": {"score": round(model_score, 1), "label": "low" if model_score >= 75 else "medium" if model_score >= 50 else "high", "issues": model_issues},
            "company_business_risk": {
                "score": round(business_score, 1),
                "label": "low" if (business_score >= 75 and coverage_label == "assessed") else "medium" if business_score >= 50 else "high",
                "issues": business_issues,
                "risk_coverage": coverage_label,
                "assessed_fraction": assessed_fraction,
                "note": "Label reflects both assessed risk severity and how much of the risk taxonomy was actually assessed; insufficient coverage cannot read as low risk.",
            },
        },
        "dominant_uncertainty_inputs": drivers[:5],
        "terminal_value_share": terminal_share,
        "investment_attractiveness_is_separate": True,
        "investment_attractiveness_note": "Valuation upside/downside vs price is reported separately and is not the same as confidence, business risk or data quality.",
        "uncertainty_interval_note": "Valuation range combines scenarios, method outputs, claim-bound adjustments and explicit AI/economic challenges; intervals widen rather than average incompatible theses.",
    }


def assess_cost_of_capital_valuation_reliability(cost_cap: dict, valuation: dict) -> dict:
    """Flag narrow WACC/terminal spreads and excessive terminal sensitivity; refuse central estimates when justified."""
    wacc = float(cost_cap.get("wacc") or 0.0)
    terminal_growth = None
    for assumption in valuation.get("assumptions") or []:
        if assumption.get("metric") == "terminal_growth":
            values = assumption.get("values") or []
            if values:
                terminal_growth = float(values[0])
            break
    if terminal_growth is None:
        terminal_growth = 0.03
    spread = wacc - terminal_growth
    terminal_dep = valuation.get("terminal_value_dependence") or {}
    terminal_share = float(terminal_dep.get("terminal_value_share") or 0.0)
    base_value = valuation.get("base_value_per_share")
    sensitivity = (valuation.get("sensitivity") or {}).get("wacc_terminal_growth") or {}
    row_values = [float(v) for v in sensitivity.get("row_values") or []]
    col_values = [float(v) for v in sensitivity.get("column_values") or []]
    cells = sensitivity.get("cells") or []
    base_cell_value = None
    wacc_plus_value = None
    growth_reference_value = None
    growth_reference_step = None

    def _nearest_index(values: list[float], target: float):
        if not values:
            return None
        return min(range(len(values)), key=lambda idx: abs(values[idx] - target))

    def _value_at(row_idx, col_idx):
        if row_idx is None or col_idx is None or row_idx >= len(cells):
            return None
        row = cells[row_idx]
        row_cells = row.get("cells") or []
        if col_idx >= len(row_cells):
            return None
        return row_cells[col_idx].get("value")

    if cells and row_values and col_values:
        row_idx = _nearest_index(row_values, wacc)
        col_idx = _nearest_index(col_values, terminal_growth)
        base_cell_value = _value_at(row_idx, col_idx)
        row_plus = _nearest_index(row_values, wacc + 0.01)
        if row_plus is not None and row_values[row_plus] > wacc:
            wacc_plus_value = _value_at(row_plus, col_idx)
        growth_plus_idx = _nearest_index(col_values, terminal_growth + 0.005)
        if growth_plus_idx is not None and col_values[growth_plus_idx] > terminal_growth:
            growth_reference_value = _value_at(row_idx, growth_plus_idx)
            growth_reference_step = col_values[growth_plus_idx] - terminal_growth
        else:
            growth_minus_idx = _nearest_index(col_values, terminal_growth - 0.005)
            if growth_minus_idx is not None and col_values[growth_minus_idx] < terminal_growth:
                growth_reference_value = _value_at(row_idx, growth_minus_idx)
                growth_reference_step = col_values[growth_minus_idx] - terminal_growth
    denominator = float(base_cell_value if base_cell_value not in (None, 0) else (base_value or 0.0))
    wacc_sensitivity = abs(float(wacc_plus_value) / denominator - 1.0) if wacc_plus_value is not None and denominator else None
    growth_sensitivity = abs(float(growth_reference_value) / denominator - 1.0) if growth_reference_value is not None and denominator else None
    beta_reliability = cost_cap.get("beta_reliability") or {}
    beta_status = str(beta_reliability.get("status") or ((cost_cap.get("company_beta_detail") or {}).get("reliability") or "unknown"))
    checks = {
        "wacc": wacc,
        "terminal_growth": terminal_growth,
        "wacc_minus_terminal_growth": spread,
        "narrow_wacc_terminal_spread": bool(spread < 0.015),
        "terminal_value_share": terminal_share,
        "excessive_terminal_value_dependence": bool(terminal_share > 0.85),
        "wacc_plus_1pp_value": wacc_plus_value,
        "terminal_growth_reference_value": growth_reference_value,
        "terminal_growth_reference_step": growth_reference_step,
        "wacc_plus_1pp_relative_change": wacc_sensitivity,
        "terminal_growth_0_5pp_relative_change": growth_sensitivity,
        "excessive_terminal_sensitivity": bool((wacc_sensitivity is not None and wacc_sensitivity > 0.35) or (growth_sensitivity is not None and growth_sensitivity > 0.35)),
        "beta_reliability_status": beta_status,
        "beta_uncertainty_range": cost_cap.get("beta_uncertainty_range"),
        "country_risk_premium_weighted": cost_cap.get("country_risk_premium_weighted"),
        "country_exposure_basis": cost_cap.get("country_exposure_basis"),
    }
    reasons = []
    if checks["narrow_wacc_terminal_spread"]:
        reasons.append("narrow_wacc_minus_terminal_growth_spread")
    if checks["excessive_terminal_value_dependence"] and checks["excessive_terminal_sensitivity"]:
        reasons.append("excessive_terminal_value_dependence_and_sensitivity")
    if checks["narrow_wacc_terminal_spread"] and beta_status in {"low", "unreliable"}:
        reasons.append("narrow_spread_with_low_reliability_beta")
    refused = bool(reasons)
    return {
        "checks": checks,
        "central_estimate_refused": refused,
        "refusal_reasons": reasons,
        "status": "conditional_scenarios_only_wacc_terminal_unreliable" if refused else "central_estimate_allowed_with_reliability_checks",
        "notice": "Narrow WACC-minus-terminal-growth spreads and excessive terminal sensitivity make a single central value unreliable; conditional scenario values are reported instead."
        if refused
        else "WACC/terminal spread and sensitivity within configured reliability thresholds.",
    }
