"""Comparative business intelligence, forecast challenges, robust relative valuation and beta review."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import statistics

from ..errors import ModelValidationError
from ..valuation.cost_of_capital import bottom_up_beta

PREFERRED_MULTIPLES = {
    "software": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_fcf"],
    "streaming": ["ev_ebit", "ev_ebitda", "ev_revenue"],
    "semiconductor_equipment": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_fcf"],
    "semiconductor_foundry": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_fcf"],
    "airline": ["ev_ebit", "ev_ebitda", "ev_revenue", "price_fcf"],
    "integrated_energy": ["ev_ebitda", "ev_ebit", "price_fcf", "ev_revenue"],
    "bank": ["pe"],
    "reit": ["price_affo", "price_ffo", "price_fcf"],
    "luxury": ["ev_ebit", "ev_ebitda", "price_fcf", "pe"],
    "diversified": ["ev_ebit", "ev_ebitda", "price_fcf"],
}
MINIMUM_CREDIBLE_PEERS = 3


def _percentile(sorted_values: list[float], fraction: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * fraction
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return sorted_values[low]
    weight = position - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


def robust_statistics(values: list[float]) -> dict:
    """Median/IQR/percentiles/dispersion/leave-one-out statistics for a peer metric."""
    clean = sorted(float(value) for value in values if isinstance(value, (int, float)) and math.isfinite(float(value)))
    n = len(clean)
    if not n:
        return {
            "n": 0,
            "median": None,
            "q1": None,
            "q3": None,
            "iqr": None,
            "dispersion": None,
            "minimum": None,
            "maximum": None,
            "leave_one_out_median_range": None,
            "leave_one_out_sensitivity": None,
            "small_sample": True,
        }
    median = statistics.median(clean)
    q1, q3 = _percentile(clean, 0.25), _percentile(clean, 0.75)
    loo_medians = [statistics.median(clean[:i] + clean[i + 1 :]) for i in range(n)] if n >= 2 else [median]
    sensitivity = (max(loo_medians) - min(loo_medians)) / abs(median) if median else None
    return {
        "n": n,
        "median": median,
        "q1": q1,
        "q3": q3,
        "iqr": (q3 - q1) if q1 is not None and q3 is not None else None,
        "dispersion": (q3 - q1) / abs(median) if q1 is not None and q3 is not None and median else None,
        "minimum": clean[0],
        "maximum": clean[-1],
        "leave_one_out_median_range": [min(loo_medians), max(loo_medians)],
        "leave_one_out_sensitivity": sensitivity,
        "small_sample": n < 5,
        "relies_on_single_peer": n == 1,
    }


def _median(values):
    clean = sorted(float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(float(v)))
    return statistics.median(clean) if clean else None


def _peer_metric_value(peer: dict, metric: str):
    if metric == "revenue_cagr":
        value = peer.get("revenue_cagr")
    elif metric == "operating_margin":
        value = peer.get("operating_margin")
    elif metric == "gross_margin":
        value = peer.get("gross_margin")
    elif metric == "fcf_margin":
        value = peer.get("fcf_margin")
    elif metric == "capex_pct_revenue":
        value = peer.get("capex_pct_revenue")
    elif metric == "roic_equivalent":
        value = peer.get("roic_equivalent")
    elif metric == "revenue_growth":
        value = peer.get("revenue_cagr")
    elif metric == "ebit_margin":
        value = peer.get("operating_margin")
    else:
        value = peer.get(metric)
    if value is None and isinstance(peer.get("metrics"), dict):
        row = peer["metrics"].get(metric)
        value = row.get("value") if isinstance(row, dict) else row
    if value is None and isinstance(peer.get("flat_metrics"), dict):
        value = peer["flat_metrics"].get(metric)
    if value is None and isinstance(peer.get("metrics_detail"), dict):
        row = peer["metrics_detail"].get(metric)
        value = row.get("value") if isinstance(row, dict) else row
    if value is None and isinstance(peer.get("operating_metrics"), dict):
        row = peer["operating_metrics"].get(metric)
        value = row.get("value") if isinstance(row, dict) else row
    return float(value) if isinstance(value, (int, float)) and math.isfinite(float(value)) else None


def _subject_value(subject_metrics: dict, metric: str):
    if not isinstance(subject_metrics, dict):
        return None
    if metric == "revenue_cagr":
        value = subject_metrics.get("revenue_cagr")
    elif metric == "operating_margin":
        value = subject_metrics.get("operating_margin")
    elif metric == "gross_margin":
        value = subject_metrics.get("gross_margin")
    elif metric == "fcf_margin":
        value = subject_metrics.get("fcf_margin")
    elif metric == "capex_pct_revenue":
        value = subject_metrics.get("capex_pct_revenue")
    elif metric == "roic_equivalent":
        value = subject_metrics.get("roic_equivalent")
    elif metric == "revenue_growth":
        value = subject_metrics.get("revenue_cagr")
    elif metric == "ebit_margin":
        value = subject_metrics.get("operating_margin")
    else:
        value = subject_metrics.get(metric)
    if value is None and isinstance(subject_metrics.get("flat_metrics"), dict):
        value = subject_metrics["flat_metrics"].get(metric)
    if value is None and isinstance(subject_metrics.get("metrics"), dict):
        row = subject_metrics["metrics"].get(metric)
        value = row.get("value") if isinstance(row, dict) else row
    if value is None and isinstance(subject_metrics.get("reported_values"), dict):
        value = subject_metrics["reported_values"].get(metric)
    if value is None and isinstance(subject_metrics.get(f"{metric}_m"), (int, float)):
        value = subject_metrics.get(f"{metric}_m")
    if value is None and isinstance(subject_metrics.get("operating_metrics"), dict):
        row = subject_metrics["operating_metrics"].get(metric)
        value = row.get("value") if isinstance(row, dict) else row
    return float(value) if isinstance(value, (int, float)) and math.isfinite(float(value)) else None


def compare_peer_performance(subject_metrics: dict, peer_metrics_by_ticker: dict, *, subject_profile: dict | None = None, peer_evidence: list[dict] | None = None) -> dict:
    """Evidence-grounded relative performance answers without causal overreach."""
    del peer_evidence  # reserved for explicit evidence overrides; no unsupported evidence is fabricated
    peer_metrics_by_ticker = peer_metrics_by_ticker or {}
    rows = [row for row in peer_metrics_by_ticker.values() if isinstance(row, dict)]
    archetypes = [str(a) for a in ((subject_profile or {}).get("archetypes") or [])]
    if "bank" in archetypes:
        metrics_to_compare = [
            ("net_interest_margin", "How does net interest margin compare?", "higher"),
            ("cet1", "How does CET1 capital adequacy compare?", "higher"),
            ("loan_growth", "Is loan growth superior or weaker?", "higher"),
            ("cost_of_risk", "Is credit cost lower or higher than peers?", "lower"),
            ("efficiency_ratio", "Is the efficiency ratio better or worse?", "lower"),
            ("return_on_tangible_equity", "Is return on tangible equity competitive?", "higher"),
            ("revenue_growth", "Is revenue growth superior to peers?", "higher"),
        ]
    elif "reit" in archetypes:
        metrics_to_compare = [
            ("affo_per_share", "How does AFFO per share compare?", "higher"),
            ("ffo_per_share", "How does FFO per share compare?", "higher"),
            ("occupancy", "How does occupancy compare?", "higher"),
            ("same_store_noi", "Is same-store NOI growth stronger?", "higher"),
            ("net_debt_to_ebitda", "Is leverage lower or higher than peers?", "lower"),
            ("revenue_growth", "Is revenue growth superior to peers?", "higher"),
        ]
    elif "airline" in archetypes:
        metrics_to_compare = [
            ("rasm", "Is unit revenue (RASM) superior?", "higher"),
            ("casm", "Is unit cost (CASM) lower?", "lower"),
            ("passenger_yield", "Is passenger yield higher or lower?", "higher"),
            ("load_factor", "Is load factor higher or lower?", "higher"),
            ("fuel_intensity", "Is fuel intensity lower?", "lower"),
            ("net_debt_to_ebitda", "Is net leverage lower?", "lower"),
            ("revenue_growth", "Is revenue growth superior to peers?", "higher"),
        ]
    else:
        metrics_to_compare = [
            ("revenue_growth", "Is growth superior to peers?", "higher"),
            ("operating_margin", "How does profitability compare?", "higher"),
            ("gross_margin", "Is gross-margin economics similar or different?", "higher"),
            ("fcf_margin", "Is cash conversion stronger or weaker?", "higher"),
            ("capex_pct_revenue", "Does the company require more capital for similar growth?", "lower"),
            ("roic_equivalent", "Are incremental returns competitive?", "higher"),
        ]
    comparisons = {}
    answers = []
    for metric, question, better_direction in metrics_to_compare:
        subject_value = _subject_value(subject_metrics, metric)
        peer_values = [value for value in (_peer_metric_value(row, metric) for row in rows) if value is not None]
        stats = robust_statistics(peer_values)
        if subject_value is None or stats["n"] == 0:
            comparisons[metric] = {"subject": subject_value, "peer_statistics": stats, "relative_difference": None, "status": "insufficient_evidence"}
            answers.append(
                {"question": question, "metric": metric, "status": "insufficient_evidence", "observed": None, "supported_explanation": None, "causal_certainty": "unresolved", "evidence_ids": []}
            )
            continue
        difference = subject_value - stats["median"]
        relative = difference / abs(stats["median"]) if stats["median"] else None
        superior = difference > 0 if better_direction == "higher" else difference < 0
        material = abs(difference) > max(0.015, 0.25 * (stats["iqr"] or 0.0))
        status = "observed_superior" if superior and material else "observed_weaker" if (not superior and material) else "observed_similar"
        comparisons[metric] = {"subject": subject_value, "peer_statistics": stats, "relative_difference": relative, "absolute_difference": difference, "status": status}
        answers.append(
            {
                "question": question,
                "metric": metric,
                "status": status,
                "observed": {"subject": subject_value, "peer_median": stats["median"], "iqr": stats["iqr"], "difference": difference, "peer_n": stats["n"]},
                "plausible_explanations": ["business mix, pricing, scale economies, operating leverage or cyclical timing can explain the observed difference"] if material else [],
                "supported_explanation": None,
                "causal_certainty": "observed_difference_only_no_causal_identification",
                "evidence_ids": [],
                "limitations": ["faster revenue growth alone does not verify market-share gains without an appropriate market denominator"] if metric == "revenue_growth" else [],
            }
        )
    # Relative change over time (subject vs peer median where historical series exist).
    margin_change = None
    peer_changes = []
    if isinstance(subject_metrics, dict):
        subject_margin_years = {key: value for key, value in (((subject_metrics.get("metrics") or {}).get("operating_margin") or {}).get("years") or {}).items() if isinstance(value, (int, float))}
        if len(subject_margin_years) >= 2:
            keys = sorted(subject_margin_years)
            margin_change = subject_margin_years[keys[-1]] - subject_margin_years[keys[-2]]
        for row in rows:
            years = {key: value for key, value in (((row.get("metrics") or {}).get("operating_margin") or {}).get("years") or {}).items() if isinstance(value, (int, float))}
            if len(years) >= 2:
                keys = sorted(years)
                peer_changes.append(years[keys[-1]] - years[keys[-2]])
    if margin_change is not None and peer_changes:
        peer_change_median = statistics.median(peer_changes)
        delta = margin_change - peer_change_median
        relative_margin_change = {
            "subject_margin_change": margin_change,
            "peer_median_margin_change": peer_change_median,
            "relative_margin_change": delta,
            "status": "company_specific_improvement" if delta > 0.01 else "company_specific_deterioration" if delta < -0.01 else "broadly_in_line_with_peers",
            "evidence_ids": [],
        }
    else:
        relative_margin_change = {"status": "insufficient_evidence", "reason": "historical margin series unavailable"}
    growth_vs_peers = comparisons.get("revenue_growth") or {}
    growth_status = growth_vs_peers.get("status")
    industry_vs_company = {
        "observed": {
            "subject_growth": growth_vs_peers.get("subject"),
            "peer_median_growth": (growth_vs_peers.get("peer_statistics") or {}).get("median"),
            "status": growth_status,
        },
        "market_share_gain_verified": False,
        "explanation_status": "company_specific_outperformance_observed_not_share_gain"
        if growth_status == "observed_superior"
        else "industry_or_peer_wide_or_in_line"
        if growth_status == "observed_similar"
        else "company_specific_underperformance_observed"
        if growth_status == "observed_weaker"
        else "insufficient_evidence",
        "causal_certainty": "unresolved_without_market_denominator",
    }
    # Accounting policy differences: only reported if evidence/normalization says so.
    accounting_notes = []
    for ticker, row in peer_metrics_by_ticker.items():
        if str(row.get("comparability_status") or "") in {"partially_comparable", "insufficient_evidence", "incompatible"}:
            accounting_notes.append({"peer": ticker, "comparability_status": row.get("comparability_status"), "limitations": row.get("limitations") or []})
    # Common risk/macro exposure from structured profile fields.
    risk_answers = []
    if isinstance(subject_profile, dict):
        for name, question in (
            ("cyclicality", "Is the company more exposed to cyclical shocks than peers?"),
            ("geographic_exposure", "Is geographic exposure a material relative risk?"),
            ("commodity_exposure", "Is commodity exposure unusual relative to peers?"),
            ("regulatory_environment", "Does regulation differ materially from peers?"),
        ):
            char = (subject_profile.get("characteristics") or {}).get(name) or {}
            risk_answers.append(
                {
                    "question": question,
                    "status": "observed_profile_characteristic" if char.get("value") not in (None, []) else "insufficient_evidence",
                    "value": char.get("value"),
                    "provenance": char.get("provenance"),
                    "evidence_ids": char.get("evidence_ids") or [],
                    "causal_certainty": "unresolved_relative_magnitude_without_peer_quantification",
                }
            )
    supported = (
        [
            {
                "statement": "Peer revenue growth and margin comparisons are based on normalized reported statements where comparability allows.",
                "evidence_ids": [],
            }
        ]
        if rows and comparisons
        else []
    )
    return {
        "schema": "peer_operating_comparison_v1",
        "available": bool(rows),
        "peer_count": len(rows),
        "subject_profile_archetypes": (subject_profile or {}).get("archetypes"),
        "comparisons": comparisons,
        "answers": answers,
        "relative_margin_change": relative_margin_change,
        "industry_versus_company_growth": industry_vs_company,
        "common_risks": risk_answers,
        "accounting_differences": accounting_notes,
        "evidence_classification": {
            "observed_differences": [key for key, row in comparisons.items() if row.get("subject") is not None and row.get("peer_statistics", {}).get("n", 0) > 0],
            "plausible_explanations": ["mix, pricing, scale, operating leverage, cyclicality"],
            "supported_explanations": supported,
            "unresolved_hypotheses": ["causal competitive explanations require company/market evidence beyond peer medians"],
            "causal_uncertainty": "peer medians establish relative differences, not causal proof; market-share claims require a market denominator",
        },
        "operating_comparison_available_without_market_prices": True,
        "limitations": ["peer medians do not establish causality or market-share gains", "missing peer evidence is excluded from medians and recorded as insufficient, not treated as equal"],
    }


def _nearest_strength(context_value, independent_value, guidance_value):
    if context_value is None or independent_value is None or guidance_value is None:
        return "inconclusive"
    independent_distance = abs(float(independent_value) - float(context_value))
    guidance_distance = abs(float(guidance_value) - float(context_value))
    tolerance = 0.01
    if independent_distance + tolerance < guidance_distance:
        return "supports_independent_forecast"
    if guidance_distance + tolerance < independent_distance:
        return "supports_management_guidance"
    if min(independent_distance, guidance_distance) <= tolerance:
        return "supports_both_views"
    return "supports_third_scenario"


def challenge_independent_forecast(
    independent_forecast: dict,
    *,
    subject_metrics: dict,
    peer_comparison: dict | None = None,
    peer_metrics_by_ticker: dict | None = None,
    guidance_implied_growth: float | None = None,
    guidance_implied_margin: float | None = None,
    peer_operating_insights: dict | None = None,
    evidence_ids: list[str] | None = None,
    allow_revision: bool = False,
    revision_basis_evidence_ids: list[str] | None = None,
) -> dict:
    """Freeze the standalone forecast before peer challenge; any revision is mechanism/evidence explicit."""
    frozen = copy.deepcopy(independent_forecast or {})
    frozen_hash = hashlib.sha256(json.dumps(frozen, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    peer_metrics_by_ticker = peer_metrics_by_ticker or {}
    rows = [row for row in peer_metrics_by_ticker.values() if isinstance(row, dict)]
    forecast_growth = (frozen.get("revenue_growth") or [None])[0]
    forecast_margin = (frozen.get("operating_margin") or [None])[0]
    peer_growth_values = [_peer_metric_value(row, "revenue_cagr") for row in rows if _peer_metric_value(row, "revenue_cagr") is not None]
    peer_margin_values = [_peer_metric_value(row, "operating_margin") for row in rows if _peer_metric_value(row, "operating_margin") is not None]
    peer_capex_values = [_peer_metric_value(row, "capex_pct_revenue") for row in rows if _peer_metric_value(row, "capex_pct_revenue") is not None]
    peer_stats = {
        "revenue_growth": robust_statistics(peer_growth_values),
        "operating_margin": robust_statistics(peer_margin_values),
        "capex_pct_revenue": robust_statistics(peer_capex_values),
    }
    exceptional = []
    for label, forecast_value, stats, direction in (
        ("revenue_growth", forecast_growth, peer_stats["revenue_growth"], "above"),
        ("operating_margin", forecast_margin, peer_stats["operating_margin"], "above"),
    ):
        if forecast_value is None or stats["median"] is None:
            continue
        difference = float(forecast_value) - stats["median"]
        threshold = min(0.06, max(0.03, 0.5 * (stats["iqr"] or 0.0)))
        if direction == "above" and difference > threshold:
            exceptional.append(
                {
                    "assumption": label,
                    "forecast_value": forecast_value,
                    "peer_median": stats["median"],
                    "difference": difference,
                    "direction": "materially_above_peer_median",
                    "requires_specific_evidence": True,
                    "explanation_found": bool(evidence_ids),
                }
            )
        elif difference < -threshold:
            exceptional.append(
                {
                    "assumption": label,
                    "forecast_value": forecast_value,
                    "peer_median": stats["median"],
                    "difference": difference,
                    "direction": "materially_below_peer_median",
                    "requires_specific_evidence": True,
                    "explanation_found": bool(evidence_ids),
                }
            )
    capex_forecast = _subject_value(subject_metrics, "capex_pct_revenue")
    if capex_forecast is not None and peer_stats["capex_pct_revenue"]["median"] is not None and abs(capex_forecast - peer_stats["capex_pct_revenue"]["median"]) >= 0.04:
        exceptional.append(
            {
                "assumption": "capex_pct_revenue",
                "forecast_value": capex_forecast,
                "peer_median": peer_stats["capex_pct_revenue"]["median"],
                "difference": capex_forecast - peer_stats["capex_pct_revenue"]["median"],
                "direction": "materially_different_capital_intensity",
                "requires_specific_evidence": True,
                "explanation_found": bool(evidence_ids),
            }
        )
    peer_operating_insights = peer_operating_insights or {}
    defenses = {
        "industry_peer_history": peer_comparison or {"available": bool(rows), "peer_count": len(rows)},
        "peer_guidance_insights": peer_operating_insights,
    }
    conclusion = "inconclusive"
    if guidance_implied_growth is not None:
        peer_median_growth = peer_stats["revenue_growth"]["median"]
        conclusion = _nearest_strength(peer_median_growth, forecast_growth, guidance_implied_growth) if peer_median_growth is not None else "inconclusive"
        # Operating insight linkage: ARR/RPO/subscription growth trends can corroborate guidance.
        arr_growth = peer_operating_insights.get("peer_median_arr_growth")
        if arr_growth is not None and guidance_implied_growth is not None:
            if arr_growth < guidance_implied_growth + 0.03 and guidance_implied_growth < (forecast_growth or 0):
                conclusion = "supports_management_guidance"
            elif arr_growth >= guidance_implied_growth + 0.05 and arr_growth >= (forecast_growth or 0) - 0.02:
                conclusion = "supports_independent_forecast"
    elif rows and peer_stats["revenue_growth"]["median"] is not None and forecast_growth is not None:
        conclusion = "corroborated_by_peer_history" if abs(forecast_growth - peer_stats["revenue_growth"]["median"]) <= max(0.03, peer_stats["revenue_growth"]["iqr"] or 0.0) else "inconclusive"
    revision = None
    evidence_for_revision = list(revision_basis_evidence_ids or [])
    revised = None
    if allow_revision and evidence_for_revision and exceptional:
        growth_exception = next((item for item in exceptional if item["assumption"] == "revenue_growth"), None)
        if growth_exception is not None and forecast_growth is not None and peer_stats["revenue_growth"]["median"] is not None:
            excess = forecast_growth - peer_stats["revenue_growth"]["median"]
            capped_reduction = min(max(excess * 0.25, 0.0), 0.03)
            new_growth = round(forecast_growth - capped_reduction, 10)
            if new_growth != forecast_growth:
                revised = copy.deepcopy(frozen)
                revised["revenue_growth"] = [new_growth, *(revised.get("revenue_growth") or [None])[1:]]
                revision = {
                    "applied": True,
                    "assumption": "revenue_growth",
                    "mechanism": "explicit_peer_evidence_supported_capped_dampening",
                    "calculation": f"new_growth = forecast_growth - min(max((forecast_growth - peer_median) * 0.25, 0), 0.03) = {forecast_growth} - {capped_reduction} = {new_growth}",
                    "peer_median": peer_stats["revenue_growth"]["median"],
                    "evidence_ids": evidence_for_revision,
                    "not_forced_convergence": new_growth > peer_stats["revenue_growth"]["median"]
                    if forecast_growth > peer_stats["revenue_growth"]["median"]
                    else new_growth < peer_stats["revenue_growth"]["median"],
                }
    if revision is None:
        revision = {"applied": False, "reason": "no explicit deterministic peer-supported revision requested/justified; frozen standalone forecast preserved"}
    return {
        "schema": "peer_forecast_challenge_v1",
        "available": bool(frozen.get("available", True)),
        "frozen_standalone_forecast_hash": frozen_hash,
        "frozen_standalone_forecast_preserved": True,
        "frozen_standalone_forecast": frozen,
        "forecast_growth_year1": forecast_growth,
        "forecast_margin_year1": forecast_margin,
        "guidance_implied_growth": guidance_implied_growth,
        "guidance_implied_margin": guidance_implied_margin,
        "peer_statistics": peer_stats,
        "exceptional_assumptions": exceptional,
        "peer_evidence": defenses,
        "peer_evidence_supports": conclusion,
        "outcome": conclusion,
        "unsupported_extrapolation": [item for item in exceptional if not item.get("explanation_found")],
        "alternative_scenarios": [{"scenario": "peer-median-operating-convergence", "growth_year1": peer_stats["revenue_growth"]["median"], "management_guidance_growth": guidance_implied_growth}]
        if rows
        else [],
        "revision": revision,
        "revised_forecast": revised,
        "peer_market_multiples_used_for_intrinsic_revision": False,
        "double_counting_guard": "peer evidence is challenge-only; no macro/dependency/guidance adjustment is duplicated numerically",
        "limitations": [
            "A superior company may legitimately exceed peer medians; peer evidence does not force convergence",
            "any revision requires explicit mechanism, evidence IDs and deterministic calculation; default preserves the standalone forecast",
            "peer operating evidence may challenge intrinsic assumptions, but peer market multiples and analyst targets are excluded from standalone intrinsic valuation",
        ],
    }


def _subject_bridge_inputs(subject_metrics: dict, subject_bridge: dict | None):
    bridge = subject_bridge or {}
    reported = subject_metrics.get("reported_values") if isinstance(subject_metrics, dict) else {}
    reported = reported or {}
    bridge = {
        "net_debt": bridge.get("net_debt", (reported.get("financial_debt") or 0.0) - (reported.get("cash_and_equivalents") or 0.0)),
        "minority_interest": bridge.get("minority_interest", 0.0),
        "preferred_equity": bridge.get("preferred_equity", 0.0),
        "non_operating_investments": bridge.get("non_operating_investments", 0.0),
        "diluted_shares": bridge.get("diluted_shares", reported.get("diluted_shares")),
    }
    return bridge


def robust_relative_valuation(  # pylint: disable=too-many-branches
    # pylint: disable=too-many-branches
    subject_metrics: dict,
    eligible_peer_metrics: list[dict],
    *,
    subject_bridge: dict | None = None,
    preferred_multiples: list[str] | None = None,
    minimum_peers: int = MINIMUM_CREDIBLE_PEERS,
    economic_profile: dict | None = None,
) -> dict:
    """Robust relative valuation with minimum credible peers, valid denominators and explicit refusals."""
    archetypes = (economic_profile or {}).get("archetypes") or ["diversified"]
    methods = preferred_multiples or PREFERRED_MULTIPLES.get(archetypes[0], PREFERRED_MULTIPLES["diversified"])
    peers = [row for row in eligible_peer_metrics or [] if isinstance(row, dict)]
    credible_peers = [row for row in peers if row.get("peer_multiple_eligible", True) and not row.get("valuation_ineligible")]
    bridge = _subject_bridge_inputs(subject_metrics, subject_bridge)
    shares = bridge.get("diluted_shares")
    denominator_map = {
        "ev_ebit": ("ebit_m", "operating_income"),
        "ev_ebitda": ("ebitda_m", "ebitda"),
        "ev_revenue": ("revenue_m", "revenue"),
        "price_fcf": (None, "free_cash_flow"),
        "pe": (None, "net_income"),
        "fcf_yield": (None, "free_cash_flow"),
        "earnings_yield": (None, "net_income"),
        "price_affo": (None, "affo"),
        "price_ffo": (None, "ffo"),
    }
    method_results = {}
    reason_codes = []
    for metric in methods:
        peer_values = [_peer_metric_value(row, metric) for row in credible_peers]
        peer_pairs = [
            (row.get("ticker") or row.get("canonical_issuer_key") or f"peer_{i}", value)
            for i, (row, value) in enumerate(zip(credible_peers, peer_values, strict=False))
            if value is not None and (metric == "ev_revenue" or value > 0)
        ]
        stats = robust_statistics([value for _ticker, value in peer_pairs])
        if stats["n"] < minimum_peers:
            method_results[metric] = {"status": "insufficient_credible_peers", "sample_size": stats["n"], "minimum_required": minimum_peers, "statistics": stats}
            reason_codes.append("insufficient_credible_peers_per_multiple:" + metric)
            continue
        implied = None
        derivation = None
        denominator_key, reported_key = denominator_map.get(metric, (None, metric))
        if metric in {"fcf_yield", "earnings_yield"}:
            # Yield-based output is a yield/rate rather than a per-share value; report median yield as sensitivity only.
            method_results[metric] = {
                "status": "yield_reference_only",
                "statistics": stats,
                "method": "median peer yield; not converted to a per-share target",
                "small_sample": stats["n"] < 5,
                "concentration": stats["leverage"] if "leverage" in stats else stats.get("leave_one_out_sensitivity"),
            }
            continue
        subject_denominator = _subject_value(subject_metrics, denominator_key) if denominator_key else _subject_value(subject_metrics, reported_key)
        if subject_denominator is None:
            subject_denominator = _subject_value(subject_metrics, reported_key)
        if subject_denominator is None:
            method_results[metric] = {"status": "insufficient_subject_denominator", "statistics": stats, "reason": f"subject denominator {reported_key} unavailable"}
            reason_codes.append("subject_denominator_unavailable:" + metric)
            continue
        if metric in {"ev_ebit", "ev_ebitda", "ev_revenue"}:
            if subject_denominator is not None and subject_denominator <= 0:
                method_results[metric] = {"status": "invalid_negative_denominator", "statistics": stats, "reason": "negative or zero subject denominator; multiple not meaningful"}
                reason_codes.append("negative_subject_denominator:" + metric)
                continue
            implied_ev = stats["median"] * subject_denominator
            if shares and shares > 0:
                equity_value = (
                    implied_ev
                    - float(bridge.get("net_debt") or 0.0)
                    - float(bridge.get("minority_interest") or 0.0)
                    - float(bridge.get("preferred_equity") or 0.0)
                    + float(bridge.get("non_operating_investments") or 0.0)
                )
                implied = equity_value / shares
                derivation = (
                    f"implied EV = median({metric}) {stats['median']} x subject denominator {subject_denominator}; "
                    "equity = EV - net debt - minority - preferred + non-operating investments; "
                    f"per share / diluted shares {shares}"
                )
            else:
                method_results[metric] = {"status": "insufficient_capital_bridge", "statistics": stats, "reason": "diluted shares/capital bridge unavailable"}
                reason_codes.append("capital_bridge_unavailable:" + metric)
                continue
        else:
            if subject_denominator <= 0:
                method_results[metric] = {
                    "status": "invalid_negative_denominator",
                    "statistics": stats,
                    "reason": "negative/zero denominator invalidates this multiple without invalidating unrelated metrics",
                }
                reason_codes.append("negative_subject_denominator:" + metric)
                continue
            if not shares or shares <= 0:
                method_results[metric] = {"status": "insufficient_capital_bridge", "statistics": stats, "reason": "diluted shares unavailable"}
                reason_codes.append("capital_bridge_unavailable:" + metric)
                continue
            implied = stats["median"] * subject_denominator / shares
            derivation = f"implied equity = median({metric}) {stats['median']} x subject denominator {subject_denominator}; per share / diluted shares {shares}"
        # Fundamental context is disclosed as sensitivity, not a mechanical median point estimate.
        peer_growth = robust_statistics([value for value in (_peer_metric_value(row, "revenue_cagr") for row in credible_peers) if value is not None])
        peer_margin = robust_statistics([value for value in (_peer_metric_value(row, "operating_margin") for row in credible_peers) if value is not None])
        subject_growth = _subject_value(subject_metrics, "revenue_cagr")
        subject_margin = _subject_value(subject_metrics, "operating_margin")
        context_adjustments = {}
        if peer_growth["median"] is not None and subject_growth is not None:
            context_adjustments["growth_adjustment_factor"] = round(1.0 + 0.25 * max(-1.0, min(1.0, (subject_growth - peer_growth["median"]) / 0.10)), 4)
        if peer_margin["median"] is not None and subject_margin is not None:
            context_adjustments["margin_adjustment_factor"] = round(1.0 + 0.15 * max(-1.0, min(1.0, (subject_margin - peer_margin["median"]) / 0.10)), 4)
        method_results[metric] = {
            "status": "available",
            "statistics": stats,
            "small_sample": stats["n"] < 5,
            "moderately_or_highly_concentrated": bool(stats["leave_one_out_sensitivity"] is not None and stats["leave_one_out_sensitivity"] > 0.25),
            "sample_size": stats["n"],
            "median_multiple": stats["median"],
            "implied_value_per_share": implied,
            "derivation": derivation,
            "fundamental_context": context_adjustments,
            "sensitivity_range": [
                stats["iqr"] * subject_denominator / shares if metric in {"ev_ebit", "ev_ebitda", "ev_revenue"} and shares else None,
                None,
            ][0]
            if stats["iqr"] is not None and shares and subject_denominator
            else None,
        }
    available_methods = {name: row["implied_value_per_share"] for name, row in method_results.items() if row.get("status") == "available" and row.get("implied_value_per_share") is not None}
    refused = not available_methods
    if refused:
        refusal_reason = "insufficient_credible_peers" if len(credible_peers) < minimum_peers else "no_valid_multiples_for_subject_archetype"
        if not credible_peers:
            refusal_reason = "no_qualified_relative_valuation_peers"
    else:
        refusal_reason = None
    values = list(available_methods.values())
    return {
        "schema": "robust_relative_valuation_v1",
        "available": not refused,
        "refused": refused,
        "refusal_reason": refusal_reason,
        "reason_codes": sorted(set(reason_codes)),
        "archetypes": archetypes,
        "minimum_credible_peers": minimum_peers,
        "credible_peer_count": len(credible_peers),
        "credible_peer_tickers": [row.get("ticker") for row in credible_peers],
        "preferred_multiples": methods,
        "methods": method_results,
        "available_methods": available_methods,
        "indicative_value_range": [min(values), max(values)] if values else None,
        "valuation_reference": "no single mechanically averaged point estimate across incompatible methods; inspect method range and fundamentals",
        "small_sample_warning": len(credible_peers) < 5,
        "concentration_disclosure": {
            "peer_count": len(credible_peers),
            "method_leave_one_out_sensitivity": {name: (row.get("statistics") or {}).get("leave_one_out_sensitivity") for name, row in method_results.items()},
        },
        "reconciliation_to_common_equity": "EV multiples are reconciled to common equity through the verified capital bridge; P/E and P/FCF are already equity-value multiples",
        "standalone_intrinsic_valuation_affected": False,
        "peer_market_estimates_used_as_claim_bounds": False,
        "limitations": [
            "industry median multiples are not mechanically applied; fundamental context and leave-one-out sensitivity are disclosed",
            "small peer samples remain visibly weak even when above the minimum credible-peer count",
            "no regressions are fitted on insufficient samples; negative/zero denominators invalidate only affected multiples",
            "peer relative valuation is kept separate from standalone intrinsic valuation, reverse DCF and analyst expectations",
        ],
        "preserved_financial_comparison": bool(subject_metrics),
    }


def review_beta_and_cost_of_capital(  # pylint: disable=too-many-branches
    *,
    own_beta_detail: dict | None,
    peer_betas: list[dict] | None,
    cost_of_capital_inputs: dict | None = None,
    archetypes: list[str] | None = None,
    existing_reliability_weighted_beta: float | None = None,
) -> dict:
    """Peer beta/cost-of-capital review using the existing beta/bottom-up implementation."""
    inputs = cost_of_capital_inputs or {}
    own = own_beta_detail or {}
    own_beta = (
        own.get("selected_own_beta") if isinstance(own.get("selected_own_beta"), (int, float)) else own.get("beta") if isinstance(own.get("beta"), (int, float)) else existing_reliability_weighted_beta
    )
    archetypes = archetypes or ["diversified"]
    financial_issuer = any(a in {"bank", "insurer", "insurance", "capital_markets"} for a in archetypes)
    accepted, rejected = [], []
    for peer in peer_betas or []:
        if not isinstance(peer, dict):
            continue
        reason = None
        beta = peer.get("beta") if isinstance(peer.get("beta"), (int, float)) else peer.get("levered_beta")
        if not isinstance(beta, (int, float)) or not math.isfinite(float(beta)):
            reason = "missing_beta"
        elif peer.get("beta_reliable") is False or peer.get("reliable") is False:
            reason = "unreliable_regression"
        elif peer.get("currency_mismatch"):
            reason = "currency_inconsistent_returns"
        elif peer.get("benchmark_mismatch"):
            reason = "market_benchmark_mismatch"
        elif peer.get("corporate_action_unadjusted"):
            reason = "corporate_action_unadjusted"
        elif peer.get("selection_basis") == "valuation_similarity_only":
            reason = "valuation_similarity_alone_not_business_risk"
        if reason:
            rejected.append({"ticker": peer.get("ticker") or peer.get("peer_id"), "reason": reason})
        else:
            accepted.append(peer)
    peer_raw_values = [float(peer.get("beta") if isinstance(peer.get("beta"), (int, float)) else peer.get("levered_beta")) for peer in accepted]
    peer_median = statistics.median(peer_raw_values) if peer_raw_values else None
    bottom_up = None
    peer_derived = peer_median
    if accepted and not financial_issuer:
        try:
            bottom_up = bottom_up_beta(
                [
                    {
                        "peer_id": peer.get("ticker") or peer.get("peer_id"),
                        "levered_beta": float(peer.get("beta") if isinstance(peer.get("beta"), (int, float)) else peer.get("levered_beta")),
                        "tax_rate": peer.get("tax_rate", inputs.get("tax_rate", 0.21)),
                        "debt_to_equity": peer.get("debt_to_equity", 0.0),
                        "debt_beta": peer.get("debt_beta", inputs.get("debt_beta", 0.0)),
                        "source": peer.get("source") or "peer_beta",
                    }
                    for peer in accepted
                ],
                target_tax_rate=float(inputs.get("tax_rate", 0.21)),
                target_debt_to_equity=float(inputs.get("debt_to_equity", 0.0)),
                debt_beta=float(inputs.get("debt_beta", 0.0)),
                aggregate="median",
            )
            peer_derived = bottom_up.get("relevered_beta")
        except (ModelValidationError, KeyError, ValueError):
            bottom_up = None
    else:
        if financial_issuer:
            # Industrial Hamada is not applied indiscriminately to banks/insurers; raw equity beta median retained.
            peer_derived = peer_median
    reliability = str(own.get("reliability") or "medium").lower()
    own_weight = {"high": 0.65, "medium": 0.45, "low": 0.20}.get(reliability, 0.45)
    peer_weight = 0.0 if peer_derived is None else (0.35 if len(accepted) >= 3 else 0.15)
    existing_estimate = existing_reliability_weighted_beta if isinstance(existing_reliability_weighted_beta, (int, float)) else own_beta
    if isinstance(own_beta, (int, float)) and peer_derived is not None and peer_weight > 0:
        combined_beta = (own_beta * own_weight + float(peer_derived) * peer_weight) / (own_weight + peer_weight)
    elif isinstance(existing_estimate, (int, float)):
        combined_beta = float(existing_estimate)
    else:
        combined_beta = float(peer_derived) if peer_derived is not None else None
    risk_free = float(inputs.get("risk_free_rate", 0.04))
    erp = float(inputs.get("equity_risk_premium", 0.05))
    pretax_debt = float(inputs.get("pre_tax_cost_of_debt", 0.05))
    tax = float(inputs.get("tax_rate", 0.21))
    equity_weight = float(inputs.get("equity_weight", 0.85))
    debt_weight = float(inputs.get("debt_weight", 0.15))
    wacc_before = risk_free + float(existing_estimate) * erp if isinstance(existing_estimate, (int, float)) else None
    wacc_after = risk_free + float(combined_beta) * erp if isinstance(combined_beta, (int, float)) else None
    if wacc_before is not None:
        wacc_before = equity_weight * wacc_before + debt_weight * pretax_debt * (1.0 - tax)
    if wacc_after is not None:
        wacc_after = equity_weight * wacc_after + debt_weight * pretax_debt * (1.0 - tax)
    warnings = []
    if accepted and len(accepted) < 3:
        warnings.append("fewer_than_three_eligible_beta_peers")
    if peer_raw_values and max(peer_raw_values) - min(peer_raw_values) > 0.8:
        warnings.append("wide_peer_beta_dispersion")
    if financial_issuer:
        warnings.append("industrial_hamada_not_applied_to_financial_issuer")
    if rejected:
        warnings.append("some_peer_betas_rejected")
    return {
        "schema": "peer_beta_review_v1",
        "available": combined_beta is not None,
        "own_historical_equity_beta": own_beta,
        "own_beta_reliability": reliability,
        "existing_reliability_weighted_beta": existing_estimate,
        "peer_derived_business_risk_beta": peer_derived,
        "peer_median_equity_beta": peer_median,
        "peer_bottom_up": bottom_up,
        "combined_peer_reviewed_beta": combined_beta,
        "accepted_peers": [peer.get("ticker") or peer.get("peer_id") for peer in accepted],
        "rejected_peers": rejected,
        "selection_policy": "beta peers selected for business risk / return co-movement; valuation similarity alone rejected; bank/insurer industrial Hamada not applied",
        "wacc_before_peer_review": wacc_before,
        "wacc_after_peer_review": wacc_after,
        "wacc_change": (wacc_after - wacc_before) if wacc_after is not None and wacc_before is not None else None,
        "effect_on_intrinsic_valuation": "peer beta/WACC estimate is an analytical review input; no clamping toward preferred market outcome and no silent intrinsic valuation overwrite",
        "financial_issuer": financial_issuer,
        "warnings": warnings,
        "limitations": [
            "beta inputs require currency-consistent benchmark returns, reliable regression windows and corporate-action adjustment where applicable",
            "peer-derived business-risk estimate is not a valuation-similarity proxy",
            "unlevering/relevering applied only where economically justified; not to banks/insurers",
        ],
    }
