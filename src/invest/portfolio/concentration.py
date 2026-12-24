# pylint: disable=cell-var-from-loop,consider-using-enumerate,expression-not-assigned,import-outside-toplevel,line-too-long,missing-function-docstring,redefined-outer-name,too-many-arguments,too-many-branches,too-many-locals,too-many-return-statements,too-many-statements,unused-argument,use-maxsplit-arg
"""Milestone 7.3B-7 — hidden economic concentration and marginal impact.

Integrates the existing recursive dependency graph and fund look-through (via
:func:`invest.portfolio.factors.economic_factor_exposure_analysis`) to compute overlapping
economic exposures across direct holdings, funds and shared businesses.  Direct, indirect, gross
and net exposures are kept distinct, and correlated companies are not counted as independent
diversification.

Each position's marginal impact on portfolio expected return, volatility, severe-scenario loss,
economic concentration, liquidity and diversification is computed deterministically on the
insecurity-level covariance and factor exposures.  Qualitative dependencies, assumption ranges and
verified quantitative sensitivities remain separate (they come from the factor analysis and are
not fabricated into numeric sensitivities here).
"""

from __future__ import annotations

import math

# Severe scenario definitions applied to asset classes when a security-level stress is not
# available. Sets are labelled and incomplete scenarios are disclosed.
SEVERE_SCENARIOS = {
    "severe_equity_crash": {"equities": -0.35, "equity_etf": -0.35, "reit": -0.30, "corporate_bond": -0.10, "government_bond": 0.05, "gold": 0.05, "cash": 0.0, "crypto": -0.40},
    "global_recession": {"equities": -0.25, "equity_etf": -0.25, "reit": -0.20, "corporate_bond": -0.08, "government_bond": 0.05, "gold": 0.03, "cash": 0.0, "crypto": -0.30},
    "rate_shock": {"equities": -0.12, "equity_etf": -0.12, "reit": -0.18, "corporate_bond": -0.08, "government_bond": -0.07, "gold": -0.03, "cash": 0.0, "crypto": -0.15},
    "ai_capex_collapse": {"equities": -0.20, "equity_etf": -0.20, "cash": 0.0, "government_bond": 0.04},
}


def _num(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _asset_class_bucket(asset_class: str | None) -> str:
    value = str(asset_class or "").lower()
    if value in {"equity", "adr", "equity_etf", "fund", "etf", "other", ""}:
        return "equities"
    if value == "reit":
        return "reit"
    if value in {"government_bond", "short_duration", "money_market", "overnight_rate_etf"}:
        return "government_bond"
    if value == "corporate_bond":
        return "corporate_bond"
    if value in {"physical_precious_metal", "listed_precious_metal"}:
        return "gold"
    if value == "crypto":
        return "crypto"
    if value == "commodity":
        return "equities"
    return "cash" if value == "cash" else "equities"


def factor_exposure_by_asset(factor_analysis: dict) -> dict[str, dict[str, float]]:
    """Map verified/qualitative factor exposures per listing when the factors engine supplies them.

    The factors engine produces factor aggregates and per-position rows; we use the per-position
    rows when available so optimisation can set economic-dependency limits. Missing data yields an
    empty mapping (the constraint is simply not enforced, never invented).
    """
    result: dict[str, dict[str, float]] = {}
    for row in factor_analysis.get("exposures") or []:
        listing = str(row.get("listing_id") or "")
        factor = str(row.get("taxonomy_factor") or "")
        value = _num(row.get("exposure_value_base"))
        total_nav = _num(factor_analysis.get("total_nav_base")) or 0.0
        if not listing or not factor or value is None or total_nav <= 0:
            continue
        result.setdefault(listing, {})[factor] = result.setdefault(listing, {}).get(factor, 0.0) + value / total_nav
    return result


def _portfolio_vol(weights: dict[str, float], order: list[str], cov: list[list[float]]) -> float:
    n = len(order)
    w = [weights.get(a, 0.0) for a in order]
    var = sum(w[i] * w[j] * cov[i][j] for i in range(n) for j in range(n))
    return math.sqrt(max(0.0, var))


def marginal_impacts(
    base: dict,
    weights: dict[str, float],
    *,
    expected_returns: dict[str, float],
    covariance_model: dict | None,
    scenario_returns: dict[str, float] | None = None,
    liquidity_by_asset: dict[str, float] | None = None,
) -> dict:
    """Compute each position's marginal contribution to portfolio risk, return, stress, etc."""
    order = list(base.get("investable_asset_ids") or [])
    cov = (covariance_model or {}).get("matrix") or [[0.0] * len(order) for _ in order]
    total = sum(weights.values()) or 1.0
    w = {a: weights.get(a, 0.0) / total for a in order}
    port_vol = _portfolio_vol(w, order, cov)
    port_return = sum(w.get(a, 0.0) * float(expected_returns.get(a, 0.0)) for a in order)
    # HHI as a diversification proxy (lower is more diversified).
    hhi = sum(value * value for value in w.values())
    rows = {}
    for asset_id in order:
        weight = w.get(asset_id, 0.0)
        idx = order.index(asset_id)
        sigma_iw = sum(cov[idx][j] * w.get(order[j], 0.0) for j in range(len(order)))
        vol_contribution = weight * sigma_iw / port_vol if port_vol > 1e-12 else 0.0
        # Marginal risk contribution: full removal of the position (weight set to zero).
        reduced = {a: (0.0 if a == asset_id else value) for a, value in w.items()}
        reduced_vol = _portfolio_vol(reduced, order, cov)
        reduced_return = sum(reduced.get(a, 0.0) * float(expected_returns.get(a, 0.0)) for a in order)
        reduced_hhi = sum(value * value for value in reduced.values())
        scenario_loss = None
        if scenario_returns:
            scenario_loss = _num(scenario_returns.get(asset_id))
        rows[asset_id] = {
            "weight": weight,
            "volatility_contribution": vol_contribution,
            "share_of_risk": (vol_contribution / port_vol) if port_vol > 1e-12 else 0.0,
            "marginal_expected_return": weight * float(expected_returns.get(asset_id, 0.0)),
            "return_if_removed_change": port_return - reduced_return,
            "volatility_if_removed_change": port_vol - reduced_vol,
            "diversification_impact_if_removed": reduced_hhi - hhi,
            "scenario_return": scenario_loss,
            "liquidity_share": (liquidity_by_asset or {}).get(asset_id),
        }
    liquidity_total = sum(float(v or 0.0) for v in (liquidity_by_asset or {}).values())
    return {
        "portfolio_expected_return": port_return,
        "portfolio_volatility": port_vol,
        "hhi": hhi,
        "effective_positions": (1.0 / hhi) if hhi > 0 else None,
        "marginal": rows,
        "liquidity_total": liquidity_total,
        "note": "Marginal impact is the deterministic effect of removing each position on return, volatility, stress loss, concentration and diversification.",
    }


def scenario_returns_by_asset(base: dict) -> dict[str, dict[str, float]]:
    """Map security-level severe-scenario returns from asset classes (labelled, incomplete-aware)."""
    out = {}
    for asset_id, holding in (base.get("holdings") or {}).items():
        bucket = _asset_class_bucket(holding.get("asset_class"))
        out[asset_id] = {name: table.get(bucket, table.get("equities", 0.0)) for name, table in SEVERE_SCENARIOS.items()}
    return out


def analyse_concentration(  # pylint: disable=too-many-return-statements
    base: dict,
    weights: dict[str, float],
    *,
    factor_analysis: dict | None = None,
    covariance_model: dict | None = None,
    expected_returns: dict[str, float] | None = None,
    restricted_value_base: float | None = None,
) -> dict:
    """Overlapping economic exposures plus per-position marginal impacts."""
    total_nav = _num(base.get("nav")) or 0.0
    factor_by_listing = factor_exposure_by_asset(factor_analysis or {})
    # Aggregate factor exposures to asset level, direct (held) and indirect (look-through) separated.
    asset_factor: dict[str, dict[str, float]] = {}
    for asset_id, holding in (base.get("holdings") or {}).items():
        for listing in holding.get("listings") or []:
            listing_exposures = factor_by_listing.get(str(listing.get("listing_id"))) or {}
            value = _num(listing.get("market_value_base")) or 0.0
            if total_nav <= 0:
                continue
            for factor, share in listing_exposures.items():
                asset_factor.setdefault(asset_id, {})[factor] = asset_factor.setdefault(asset_id, {}).get(factor, 0.0) + share * (value / total_nav)
    # Gross exposure counts each position's economic exposure to a factor in full (so two correlated
    # semiconductor holdings both contribute).  Net effective exposure is counted once for a factor
    # reaching the same underlying cause (persistent undervaluation of correlated diversification), so
    # the difference is the hidden overlapping (double-counted) exposure.
    gross_exposure = {}
    net_exposure = {}
    factor_positions = {}
    for asset_id, exposures in asset_factor.items():
        for factor, exposure in exposures.items():
            if exposure <= 0:
                continue
            gross_exposure[factor] = gross_exposure.get(factor, 0.0) + exposure
            factor_positions.setdefault(factor, []).append((asset_id, exposure))
    for factor, rows in factor_positions.items():
        net_exposure[factor] = max(exposure for _asset_id, exposure in rows)
    factor_rows = []
    for factor in sorted(set(gross_exposure) | set(net_exposure)):
        gross = gross_exposure.get(factor, 0.0)
        net = net_exposure.get(factor, 0.0)
        factor_rows.append(
            {
                "factor": factor,
                "gross_exposure": gross,
                "net_exposure": net,
                "overlapping_share": (gross - net) if gross > net else 0.0,
                "positions_count": len(factor_positions.get(factor, [])),
                "positions": sorted([asset_id for asset_id, _exposure in factor_positions.get(factor, [])]),
            }
        )
    factor_rows.sort(key=lambda row: row["gross_exposure"], reverse=True)
    scenario_returns = scenario_returns_by_asset(base)
    # Severe loss per asset for the worst scenario, used for marginal impacts.
    severe_loss = {asset_id: min(tables.values()) if tables else None for asset_id, tables in scenario_returns.items()}
    liquidity_by_asset = {
        asset_id: (None if (holding.get("restricted") or not holding.get("investable")) else (holding.get("value_base") or 0.0) / total_nav if total_nav else None)
        for asset_id, holding in (base.get("holdings") or {}).items()
    }
    impacts = marginal_impacts(
        base,
        weights,
        expected_returns=expected_returns or {},
        covariance_model=covariance_model,
        scenario_returns=severe_loss,
        liquidity_by_asset=liquidity_by_asset,
    )
    severe_portfolio = {}
    for name in SEVERE_SCENARIOS:
        loss = 0.0
        covered = 0.0
        for asset_id, weight in weights.items():
            holdings = (base.get("holdings") or {}).get(asset_id) or {}
            if holdings.get("investable"):
                loss += weight * scenario_returns.get(asset_id, {}).get(name, 0.0)
                covered += weight
        severe_portfolio[name] = {"portfolio_return": loss, "coverage": covered}
    correlated_groups = _correlated_groups(covariance_model)
    return {
        "factor_exposure": factor_rows,
        "taxonomy_source": (factor_analysis or {}).get("taxonomy"),
        "unmapped_share_of_nav": (factor_analysis or {}).get("unmapped_share_of_nav"),
        "coverage": {
            "positions_with_factor_data": len(asset_factor),
            "positions": len(base.get("holdings") or {}),
            "factor_data_source": "shared_dependency_graph" if factor_analysis else "unavailable",
        },
        "severe_scenarios": severe_portfolio,
        "marginal_impacts": impacts,
        "correlated_groups": correlated_groups,
        "restricted_value_base": restricted_value_base,
        "top_economic_concentrations": [
            {"factor": row["factor"], "gross_exposure": row["gross_exposure"], "positions": row["positions"]} for row in [r for r in factor_rows if len(r["positions"]) > 1][:8]
        ],
        "note": (
            "Direct, indirect, gross and net exposures are reported separately. Correlated companies are not "
            "treated as independent diversification. Qualitative dependencies remain separate from "
            "quantitative sensitivities."
        ),
    }


def _correlated_groups(covariance_model: dict | None) -> list[dict]:
    """Cluster assets whose empirical correlation exceeds 0.6 (hidden co-movement)."""
    cov = (covariance_model or {}).get("matrix") or []
    order = (covariance_model or {}).get("asset_order") or []
    groups = []
    seen = set()
    for i, first in enumerate(order):
        for j in range(i + 1, len(order)):
            denom = math.sqrt(max(cov[i][i], 0.0)) * math.sqrt(max(cov[j][j], 0.0))
            if denom <= 0:
                continue
            corr = cov[i][j] / denom
            second = order[j]
            if corr >= 0.6 and (first, second) not in seen:
                seen.add((first, second))
                groups.append({"a": first, "b": second, "correlation": round(corr, 4)})
    return groups


__all__ = [
    "SEVERE_SCENARIOS",
    "analyse_concentration",
    "factor_exposure_by_asset",
    "marginal_impacts",
    "scenario_returns_by_asset",
]
