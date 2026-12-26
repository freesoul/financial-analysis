"""Comparative business intelligence, forecast challenges, robust relative valuation and beta review."""
# pylint: disable=too-many-lines

from __future__ import annotations

import copy
import hashlib
import json
import math
import statistics

from ..errors import ModelValidationError
from ..valuation.cost_of_capital import bottom_up_beta
from .financial_reconciliation import UNRESOLVED_CLAIM_STATUSES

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


def _eligible_peer_rows(rows: list[dict], basket: str, metric: str | None = None) -> list[dict]:
    """Defensive basket/metric eligibility filter for direct component callers."""
    eligible = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        baskets = row.get("baskets")
        if baskets is not None and basket not in (baskets or []):
            continue
        if row.get(f"{basket}_eligible") is False:
            continue
        metric_map = row.get("metric_eligibility") if isinstance(row.get("metric_eligibility"), dict) else {}
        if metric is not None and metric_map.get(metric) is False:
            continue
        if row.get("comparability_status") in {"incompatible", "insufficient_evidence"} and metric is None:
            continue
        eligible.append(row)
    return eligible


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


def compare_peer_performance(  # pylint: disable=too-many-branches
    subject_metrics: dict, peer_metrics_by_ticker: dict, *, subject_profile: dict | None = None, peer_evidence: list[dict] | None = None
) -> dict:
    """Evidence-grounded relative performance answers without causal overreach."""
    del peer_evidence  # reserved for explicit evidence overrides; no unsupported evidence is fabricated
    peer_metrics_by_ticker = peer_metrics_by_ticker or {}
    rows = [row for row in peer_metrics_by_ticker.values() if isinstance(row, dict)]
    rows = _eligible_peer_rows(rows, "economic_comparables")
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
        metric_rows = _eligible_peer_rows(rows, "economic_comparables", metric)
        value_pairs = []
        for row in metric_rows:
            value = _peer_metric_value(row, metric)
            if value is not None:
                value_pairs.append((row.get("ticker") or row.get("canonical_issuer_key") or f"peer_{len(value_pairs)}", value))
        peer_values = [value for _ticker, value in value_pairs]
        stats = robust_statistics(peer_values)
        stats["contributors"] = [ticker for ticker, _value in value_pairs]
        stats["sample_size_reconciles"] = stats["n"] == len(stats["contributors"])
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


FORECAST_CHALLENGE_CLASSIFICATIONS = (
    "historical_peer_divergence",
    "historical_peer_consistency",
    "forward_peer_corroboration",
    "forward_peer_challenge",
    "structural_competitive_difference",
    "potential_market_share_change",
    "unresolved_disagreement",
    "insufficient_comparable_evidence",
    "incompatible_comparison",
)

_LEGACY_CHALLENGE_CLASSIFICATION = {
    "historical_peer_consistency": "corroborated",
    "forward_peer_corroboration": "corroborated",
    "forward_peer_challenge": "challenged",
    "historical_peer_divergence": "unresolved",
    "structural_competitive_difference": "unresolved",
    "potential_market_share_change": "unresolved",
    "unresolved_disagreement": "unresolved",
    "insufficient_comparable_evidence": "insufficient_evidence",
    "incompatible_comparison": "incompatible",
}

_HARD_INCOMPATIBILITY_FLAGS = (
    "period_compatible",
    "horizon_compatible",
    "annual_vs_ttm_compatible",
    "currency_compatible",
    "organic_vs_inorganic_compatible",
)
_INCOMPATIBILITY_REASONS = {
    "incompatible_period",
    "incompatible_horizon",
    "annual_vs_ttm_mixed",
    "incompatible_currency",
    "organic_vs_inorganic_mixed",
    "different_business_model_denominator",
    "different_fiscal_calendar",
}
_SUPPORT_OUTPERFORMANCE = {"supports_subject_outperformance", "supports_outperformance", "supports_independent_forecast", "subject_outperformance"}
_SUPPORT_UNDERPERFORMANCE = {"supports_subject_underperformance", "supports_underperformance", "supports_lower_growth", "subject_underperformance"}
_CONTRADICT_FORECAST = {"contradicts_subject_forecast", "contradicts_forecast", "supports_management_guidance", "peer_forward_challenge"}
_MARKET_SHARE_TYPES = {"market_share_denominator", "market_share_change", "market_share_evidence"}


def _normalise_contributing_rows(context: dict | None) -> dict:
    """Extract comparable peer growth statistics and comparability status from the comparison context."""
    context = context if isinstance(context, dict) else {}
    status = context.get("status") or context.get("comparability_status") or "comparable"
    reasons = [str(item) for item in (context.get("incompatibility_reasons") or []) if item]
    flags = context.get("comparability_flags") if isinstance(context.get("comparability_flags"), dict) else {}
    incompatible = (
        any(flags.get(flag) is False for flag in _HARD_INCOMPATIBILITY_FLAGS)
        or any(reason in _INCOMPATIBILITY_REASONS for reason in reasons)
        or str(status) in {"incompatible", "incompatible_comparison"}
    )
    growth = context.get("revenue_growth") if isinstance(context.get("revenue_growth"), dict) else {}
    return {
        "status": "incompatible_comparison" if incompatible else ("comparable" if growth.get("n") else "insufficient_comparable_evidence"),
        "incompatible": incompatible,
        "incompatibility_reasons": reasons,
        "comparability_flags": flags,
        "peer_sample_adequate": bool(context.get("peer_sample_adequate")) if context.get("peer_sample_adequate") is not None else None,
    }


def _growth_history_summary(subject_growth_history) -> dict:
    """Summarise historical subject-vs-peer relative growth without inferring causality."""
    gaps: list[float] = []
    if isinstance(subject_growth_history, dict):
        raw = subject_growth_history.get("relative_gaps") or subject_growth_history.get("periods") or []
        if isinstance(subject_growth_history.get("median_relative_gap"), (int, float)) and not raw:
            gaps = [float(subject_growth_history["median_relative_gap"])]
        else:
            subject_growth_history = raw
    if isinstance(subject_growth_history, (list, tuple)):
        for item in subject_growth_history:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                gaps.append(float(item))
            elif isinstance(item, dict):
                gap = item.get("relative_gap")
                if not isinstance(gap, (int, float)):
                    subject = item.get("subject_growth")
                    peer = item.get("peer_median_growth")
                    if isinstance(subject, (int, float)) and isinstance(peer, (int, float)):
                        gap = float(subject) - float(peer)
                if isinstance(gap, (int, float)) and not isinstance(gap, bool):
                    gaps.append(float(gap))
    if not gaps:
        return {"periods_available": 0, "median_relative_gap": None, "mean_relative_gap": None, "persistent_outperformance": False, "persistent_underperformance": False, "consistent": False}
    median_gap = float(statistics.median(gaps))
    positive = sum(1 for gap in gaps if gap > 0.01)
    negative = sum(1 for gap in gaps if gap < -0.01)
    persistent_outperformance = len(gaps) >= 2 and median_gap >= 0.02 and positive >= max(2, math.ceil(len(gaps) / 2))
    persistent_underperformance = len(gaps) >= 2 and median_gap <= -0.02 and negative >= max(2, math.ceil(len(gaps) / 2))
    return {
        "periods_available": len(gaps),
        "median_relative_gap": round(median_gap, 6),
        "mean_relative_gap": round(sum(gaps) / len(gaps), 6),
        "persistent_outperformance": persistent_outperformance,
        "persistent_underperformance": persistent_underperformance,
        "consistent": persistent_outperformance or persistent_underperformance or all(abs(gap) <= 0.02 for gap in gaps),
    }


def _forward_peer_growth_summary(forward_peer_growth, peer_rows: list[dict]) -> dict:
    """Collect comparable forward peer guidance growth; missing evidence stays missing."""
    pairs: list[tuple[str, float]] = []
    rejected: list[dict] = []
    if isinstance(forward_peer_growth, dict):
        for ticker, value in forward_peer_growth.items():
            if isinstance(value, dict):
                if value.get("comparable") is False or value.get("horizon_compatible") is False:
                    rejected.append({"ticker": ticker, "reason": "incomparable_forward_evidence"})
                    continue
                value = value.get("forward_revenue_growth", value.get("forward_growth"))
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                pairs.append((str(ticker), float(value)))
    elif isinstance(forward_peer_growth, (list, tuple)):
        for item in forward_peer_growth:
            if not isinstance(item, dict):
                continue
            ticker = str(item.get("ticker") or item.get("canonical_issuer_key") or "peer")
            if item.get("comparable") is False or item.get("horizon_compatible") is False:
                rejected.append({"ticker": ticker, "reason": "incomparable_forward_evidence"})
                continue
            value = item.get("forward_revenue_growth", item.get("forward_growth"))
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                pairs.append((ticker, float(value)))
    for row in peer_rows:
        ticker = str(row.get("ticker") or row.get("canonical_issuer_key") or "peer")
        if row.get("forward_comparable") is False or row.get("forward_horizon_compatible") is False:
            if any(key in row for key in ("forward_revenue_growth", "forward_growth", "revenue_growth_forward")):
                rejected.append({"ticker": ticker, "reason": "incomparable_forward_evidence"})
            continue
        value = row.get("forward_revenue_growth", row.get("forward_growth", row.get("revenue_growth_forward")))
        if isinstance(value, (int, float)) and not isinstance(value, bool) and ticker not in {t for t, _v in pairs}:
            pairs.append((ticker, float(value)))
    values = [value for _ticker, value in pairs]
    stats = robust_statistics(values)
    return {
        "available": len(values) >= 2,
        "n": len(values),
        "median": stats.get("median"),
        "iqr": stats.get("iqr"),
        "min": min(values) if values else None,
        "max": max(values) if values else None,
        "contributors": [ticker for ticker, _value in pairs],
        "rejected": rejected,
    }


def _competitive_evidence_summary(competitive_evidence) -> dict:
    """Require traceable locators for affirmative competitive or market-share evidence."""
    items = competitive_evidence.get("items") if isinstance(competitive_evidence, dict) else competitive_evidence
    items = items if isinstance(items, (list, tuple)) else []
    accepted: list[dict] = []
    rejected: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            rejected.append({"reason": "malformed_evidence", "evidence": repr(item)[:120]})
            continue
        locator = item.get("evidence_id") or item.get("source_url") or item.get("document_id")
        if not locator:
            rejected.append({"type": item.get("type"), "reason": "unsupported_causal_explanation_missing_locator"})
            continue
        kind = str(item.get("type") or item.get("kind") or "unspecified")
        direction = str(item.get("direction") or item.get("supports") or "neutral")
        entry = {
            "type": kind,
            "direction": direction,
            "evidence_id": item.get("evidence_id"),
            "source_url": item.get("source_url"),
            "document_id": item.get("document_id"),
            "mechanism": item.get("mechanism"),
            "independent": bool(item.get("independent", True)),
            "market_denominator": item.get("market_denominator") or item.get("denominator"),
            "supports_subject_outperformance": direction in _SUPPORT_OUTPERFORMANCE,
            "supports_subject_underperformance": direction in _SUPPORT_UNDERPERFORMANCE,
            "contradicts_subject_forecast": direction in _CONTRADICT_FORECAST,
            "is_market_share": kind in _MARKET_SHARE_TYPES,
        }
        accepted.append(entry)
    market_share = [entry for entry in accepted if entry["is_market_share"]]
    return {
        "accepted": accepted,
        "rejected": rejected,
        "affirmative_challenge": [entry for entry in accepted if entry["contradicts_subject_forecast"]],
        "affirmative_structural": [
            entry
            for entry in accepted
            if (entry["supports_subject_outperformance"] or entry["supports_subject_underperformance"]) and not entry["is_market_share"]
        ],
        "market_share_with_denominator": [entry for entry in market_share if entry.get("market_denominator")],
        "market_share_hypotheses_unverified": [entry for entry in market_share if not entry.get("market_denominator")],
    }


def challenge_independent_forecast(  # pylint: disable=too-many-branches,too-many-statements,too-many-locals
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
    subject_growth_history=None,
    forward_peer_growth=None,
    comparability: dict | None = None,
    competitive_evidence=None,
) -> dict:
    """Freeze the standalone forecast before peer challenge; any revision is mechanism/evidence explicit.

    Historical peer divergence is evaluated separately from forward contradictions. A forecast that
    differs from historical peer growth produces an investigative question, not a material challenge,
    unless comparable forward evidence or traceable economic evidence contradicts it.
    """
    frozen = copy.deepcopy(independent_forecast or {})
    frozen_hash = hashlib.sha256(json.dumps(frozen, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    peer_metrics_by_ticker = peer_metrics_by_ticker or {}
    rows = [row for row in peer_metrics_by_ticker.values() if isinstance(row, dict)]
    rows = _eligible_peer_rows(rows, "economic_comparables")
    forecast_growth = (frozen.get("revenue_growth") or [None])[0]
    forecast_margin = (frozen.get("operating_margin") or [None])[0]
    peer_growth_pairs = [
        (row.get("ticker") or row.get("canonical_issuer_key"), value)
        for row in _eligible_peer_rows(rows, "economic_comparables", "revenue_cagr")
        if (value := _peer_metric_value(row, "revenue_cagr")) is not None
    ]
    peer_margin_pairs = [
        (row.get("ticker") or row.get("canonical_issuer_key"), value)
        for row in _eligible_peer_rows(rows, "economic_comparables", "operating_margin")
        if (value := _peer_metric_value(row, "operating_margin")) is not None
    ]
    peer_capex_pairs = [
        (row.get("ticker") or row.get("canonical_issuer_key"), value)
        for row in _eligible_peer_rows(rows, "economic_comparables", "capex_pct_revenue")
        if (value := _peer_metric_value(row, "capex_pct_revenue")) is not None
    ]
    peer_stats = {
        "revenue_growth": {**robust_statistics([value for _t, value in peer_growth_pairs]), "contributors": [t for t, _v in peer_growth_pairs]},
        "operating_margin": {**robust_statistics([value for _t, value in peer_margin_pairs]), "contributors": [t for t, _v in peer_margin_pairs]},
        "capex_pct_revenue": {**robust_statistics([value for _t, value in peer_capex_pairs]), "contributors": [t for t, _v in peer_capex_pairs]},
    }
    for stats in peer_stats.values():
        stats["sample_size_reconciles"] = stats.get("n") == len(stats.get("contributors") or [])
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
        threshold = min(0.06, max(0.03, 0.5 * (peer_stats["revenue_growth"]["iqr"] or 0.0)))
        conclusion = "corroborated_by_peer_history" if abs(forecast_growth - peer_stats["revenue_growth"]["median"]) <= threshold else "inconclusive"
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
    growth_stats = peer_stats.get("revenue_growth") or {}
    comparability_context = {}
    if isinstance(peer_comparison, dict):
        for key in ("status", "comparability_status", "incompatibility_reasons", "comparability_flags", "peer_sample_adequate", "revenue_growth"):
            if key in peer_comparison:
                comparability_context[key] = peer_comparison[key]
    if isinstance(comparability, dict):
        comparability_context.update(comparability)
    elif comparability is not None:
        comparability_context["status"] = str(comparability)
    comparability_info = _normalise_contributing_rows(comparability_context)
    history_source = subject_growth_history
    if history_source is None and isinstance(subject_metrics, dict):
        history_source = subject_metrics.get("revenue_growth_history") or subject_metrics.get("relative_growth_history")
    historical_relative = _growth_history_summary(history_source)
    forward_input = forward_peer_growth
    if forward_input is None and isinstance(peer_operating_insights, dict):
        forward_input = peer_operating_insights.get("peer_forward_growth")
    forward_peers = _forward_peer_growth_summary(forward_input, rows)
    evidence_summary = _competitive_evidence_summary(competitive_evidence)
    investigative_questions: list[str] = []
    required_evidence: list[str] = []
    market_share_analysis: dict = {
        "inferred_from_relative_growth": False,
        "potential_market_share_gain": None,
        "potential_market_share_loss": None,
        "requires_market_denominator": True,
        "verified_with_denominator": bool(evidence_summary["market_share_with_denominator"]),
    }

    n = int(growth_stats.get("n") or 0)
    sample_adequate = comparability_info["peer_sample_adequate"] if comparability_info["peer_sample_adequate"] is not None else n >= 3
    threshold = min(0.06, max(0.03, 0.5 * (growth_stats.get("iqr") or 0.0)))
    difference_signed = (float(forecast_growth) - float(growth_stats["median"])) if forecast_growth is not None and growth_stats.get("median") is not None else None
    difference = abs(difference_signed) if difference_signed is not None else None
    within_threshold = difference is not None and difference <= threshold

    if comparability_info["incompatible"]:
        forecast_classification = "incompatible_comparison"
        evidence_sufficiency = "incompatible_period_or_measurement"
        investigative_questions.append("Reconstruct comparable periods, measurement bases and business scope before comparing the forecast with peers.")
        required_evidence.append("period-, currency- and scope-comparable peer revenue growth")
    elif forecast_growth is None or not n or not rows:
        forecast_classification = "insufficient_comparable_evidence"
        evidence_sufficiency = "no_eligible_economic_peer_contributors"
        investigative_questions.append("Acquire economically comparable peers with verified revenue growth before challenging the forecast.")
    elif not sample_adequate:
        forecast_classification = "insufficient_comparable_evidence"
        evidence_sufficiency = "narrow_peer_sample_cannot_establish_strong_challenge"
        investigative_questions.append(f"A peer sample of {n} is too narrow to establish a material forecast contradiction; expand verified peers.")
        required_evidence.append("at least three economically comparable peers with verified revenue growth")
    elif within_threshold:
        forward_close = forward_peers["available"] and forward_peers.get("median") is not None and abs(float(forecast_growth) - float(forward_peers["median"])) <= max(threshold, 0.03)
        if forward_close:
            forecast_classification = "forward_peer_corroboration"
            evidence_sufficiency = "comparable_forward_peer_evidence_corroborates_forecast"
        else:
            forecast_classification = "historical_peer_consistency"
            evidence_sufficiency = "sufficient_within_peer_dispersion"
    else:
        # The forecast diverges from historical peer growth. Classify the divergence before deciding
        # whether it is a forward challenge; historical divergence alone is an investigative question.
        forward_challenge = False
        forward_corroboration = False
        if forward_peers["available"] and forward_peers.get("median") is not None:
            forward_gap = float(forecast_growth) - float(forward_peers["median"])
            forward_threshold = max(0.03, min(0.06, 0.5 * (forward_peers.get("iqr") or 0.0)))
            if abs(forward_gap) > forward_threshold:
                forward_challenge = True
            else:
                forward_corroboration = True
        expected_outperformance_gap = historical_relative.get("median_relative_gap")
        persistent_outperformance = bool(historical_relative.get("persistent_outperformance"))
        persistent_underperformance = bool(historical_relative.get("persistent_underperformance"))
        consistent_with_history = False
        if persistent_outperformance and difference_signed is not None and difference_signed > 0 and expected_outperformance_gap is not None:
            consistent_with_history = difference_signed <= max(2.0 * float(expected_outperformance_gap), 2.0 * threshold + 0.02)
        if persistent_underperformance and difference_signed is not None and difference_signed < 0 and expected_outperformance_gap is not None:
            consistent_with_history = abs(difference_signed) <= max(2.0 * abs(float(expected_outperformance_gap)), 2.0 * threshold + 0.02)
        if forward_challenge:
            forecast_classification = "forward_peer_challenge"
            evidence_sufficiency = "comparable_forward_peer_evidence_contradicts_forecast"
        elif forward_corroboration:
            forecast_classification = "forward_peer_corroboration"
            evidence_sufficiency = "comparable_forward_peer_evidence_corroborates_forecast"
        elif consistent_with_history:
            forecast_classification = "structural_competitive_difference"
            evidence_sufficiency = "forecast_consistent_with_historical_relative_outperformance"
            investigative_questions.append("Verify whether the historical relative outperformance persists or reflects a one-off or acquisition-driven period.")
        elif evidence_summary["affirmative_challenge"]:
            forecast_classification = "forward_peer_challenge"
            evidence_sufficiency = "affirmative_economic_evidence_contradicts_forecast"
        elif evidence_summary["market_share_with_denominator"]:
            forecast_classification = "potential_market_share_change"
            evidence_sufficiency = "market_share_evidence_with_independent_denominator"
        elif evidence_summary["affirmative_structural"]:
            forecast_classification = "structural_competitive_difference"
            evidence_sufficiency = "affirmative_competitive_evidence_supports_structural_difference"
        elif guidance_implied_growth is not None:
            peer_median = float(growth_stats["median"])
            peer_direction = "below" if peer_median < float(forecast_growth) - threshold else ("above" if peer_median > float(forecast_growth) + threshold else "aligned")
            guidance_value = float(guidance_implied_growth)
            forecast_value = float(forecast_growth)
            guidance_direction = "below" if guidance_value < forecast_value - 0.5 * threshold else ("above" if guidance_value > forecast_value + 0.5 * threshold else "aligned")
            if peer_direction == guidance_direction and peer_direction != "aligned":
                forecast_classification = "forward_peer_challenge"
                evidence_sufficiency = "comparable_peer_history_and_management_guidance_both_contradict_forecast"
            else:
                forecast_classification = "unresolved_disagreement"
                evidence_sufficiency = "peer_history_and_management_guidance_disagree_with_each_other_or_with_forecast"
                investigative_questions.append("Resolve why peer history and management guidance point in opposite directions versus the standalone forecast.")
        else:
            forecast_classification = "historical_peer_divergence"
            evidence_sufficiency = "historical_divergence_without_comparable_forward_contradiction"
            investigative_questions.append(
                "Investigate whether the divergence reflects market-share change, structural competitive difference or incompatible peer economics; "
                "do not treat it as a contradiction without forward evidence."
            )
            required_evidence.append("comparable forward peer guidance, market-share denominator evidence or traceable competitive-deterioration evidence")
        if difference_signed is not None and difference_signed > 0:
            if float(growth_stats["median"]) <= 0:
                if evidence_summary["market_share_with_denominator"]:
                    market_share_analysis["potential_market_share_gain"] = "supported_by_denominator_evidence"
                else:
                    market_share_analysis["potential_market_share_gain"] = "hypothesis_unverified_no_market_denominator"
                    investigative_questions.append("A peer decline with subject growth is only a market-share hypothesis; establish an independent market denominator before concluding share gains.")
            else:
                market_share_analysis["potential_market_share_gain"] = "requires_market_denominator_evidence"
        elif difference_signed is not None and difference_signed < 0:
            market_share_analysis["potential_market_share_loss"] = "requires_market_denominator_evidence"
    if evidence_summary["market_share_hypotheses_unverified"]:
        investigative_questions.append("Market-share evidence without an independent market denominator was recorded as an unverified hypothesis.")

    challenge_classification = _LEGACY_CHALLENGE_CLASSIFICATION[forecast_classification]
    material_challenge = forecast_classification == "forward_peer_challenge"
    return {
        "schema": "peer_forecast_challenge_v1",
        "methodology_version": "wp1_historical_divergence_vs_forward_challenge",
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
        "forecast_challenge_classification": forecast_classification,
        "challenge_classification": challenge_classification,
        "challenge_evidence_sufficiency": evidence_sufficiency,
        "material_challenge": material_challenge,
        "material_challenge_basis": evidence_sufficiency if material_challenge else None,
        "comparability": {
            "status": comparability_info["status"],
            "incompatible": comparability_info["incompatible"],
            "incompatibility_reasons": comparability_info["incompatibility_reasons"],
            "comparability_flags": comparability_info["comparability_flags"],
            "peer_sample_size": n,
            "peer_sample_adequate": sample_adequate,
            "dispersion_iqr": growth_stats.get("iqr"),
            "threshold": threshold,
            "difference_vs_peer_median": difference_signed,
        },
        "historical_relative_growth": historical_relative,
        "forward_peer_evidence": {**forward_peers, "source": "comparability_verified_peer_forward_guidance"},
        "competitive_evidence": {
            "accepted_count": len(evidence_summary["accepted"]),
            "rejected_count": len(evidence_summary["rejected"]),
            "rejected": evidence_summary["rejected"],
            "affirmative_challenge_ids": [entry.get("evidence_id") or entry.get("source_url") or entry.get("document_id") for entry in evidence_summary["affirmative_challenge"]],
            "affirmative_structural_ids": [entry.get("evidence_id") or entry.get("source_url") or entry.get("document_id") for entry in evidence_summary["affirmative_structural"]],
            "market_share_evidence": list(evidence_summary["market_share_with_denominator"] + evidence_summary["market_share_hypotheses_unverified"]),
        },
        "market_share_analysis": market_share_analysis,
        "investigative_questions": list(dict.fromkeys(investigative_questions)),
        "required_evidence_to_resolve": list(dict.fromkeys(required_evidence)),
        "material_challenge_requires": "comparable forward peer contradiction, traceable economic evidence or corroborated management guidance against a sufficiently broad and comparable peer sample",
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
            "historical peer divergence is not a forecast contradiction without comparable forward or traceable economic evidence",
            "market-share changes require an independent market denominator and are never inferred from relative growth alone",
            "any revision requires explicit mechanism, evidence IDs and deterministic calculation; default preserves the standalone forecast",
            "peer operating evidence may challenge intrinsic assumptions, but peer market multiples and analyst targets are excluded from standalone intrinsic valuation",
        ],
    }


def _timestamp_diff_days(left: object, right: object) -> int | None:
    from datetime import date  # pylint: disable=import-outside-toplevel

    def parse(value):
        text = str(value or "")[:10]
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None

    a, b = parse(left), parse(right)
    if a is None or b is None:
        return None
    return abs((a - b).days)


def _claim_value_status(claims: dict, key: str, *, required: bool = True) -> tuple[float | None, str, bool]:
    """Return (value, status, resolved) without turning unresolved evidence into zero."""
    claim = claims.get(key) if isinstance(claims.get(key), dict) else None
    if claim is None:
        return (None, "missing_and_unresolved", False) if required else (0.0, "economically_inapplicable", True)
    status = str(claim.get("status") or "missing_and_unresolved")
    value = claim.get("value_m")
    if status in UNRESOLVED_CLAIM_STATUSES or status in {"missing", "unresolved", "unavailable"}:
        return None, status, False
    if status in {
        "explicitly_zero",
        "verified_zero",
        "economically_inapplicable",
        "already_included_elsewhere",
        "evidence_bounded_immaterial",
        "independently_corroborated_absence",
        "no_disclosure_detected",
        "incomplete_document_extraction",
    }:
        # Zero/inapplicable/absence statuses are valid explicit evidence states only when the
        # authoritative claim assessment classified them as resolved; no numeric zero inference.
        if status in UNRESOLVED_CLAIM_STATUSES:
            return None, status, False
        return 0.0, status, True
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return float(value), status, True
    return None, "missing_value_for_status:" + status, False


def _explicit_component(raw: object, _key: str) -> tuple[float | None, str, bool]:  # pylint: disable=too-many-return-statements
    if raw is None:
        return None, "missing_and_unresolved", False
    if isinstance(raw, dict):
        status = str(raw.get("status") or "caller_supplied")
        value = raw.get("value", raw.get("value_m"))
        if status in UNRESOLVED_CLAIM_STATUSES or status in {"missing", "unresolved", "conflicting", "stale"}:
            return None, status, False
        if status in {"explicitly_zero", "verified_zero", "economically_inapplicable", "already_included_elsewhere", "independently_corroborated_absence", "evidence_bounded_immaterial"}:
            return 0.0, status, True
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            return float(value), status, True
        return None, "missing_value", False
    if isinstance(raw, (int, float)) and math.isfinite(float(raw)):
        return float(raw), "directly_verified", True
    return None, "missing_and_unresolved", False


def _subject_equity_bridge(  # pylint: disable=too-many-locals,too-many-branches,too-many-statements,too-many-return-statements
    subject_metrics: dict, *, capital_claims: dict | None = None, subject_bridge: dict | None = None
) -> dict:
    """Build a verified EV-to-common-equity bridge; missing claims never become zeros.

    ``capital_claims`` is the authoritative output of
    ``invest.analysis.financial_reconciliation.assess_capital_claims``. ``subject_bridge`` is an
    explicit component contract for isolated callers/tests and may also supply share/ADS metadata.
    """
    subject_metrics = subject_metrics if isinstance(subject_metrics, dict) else {}
    reported = subject_metrics.get("reported_values") if isinstance(subject_metrics.get("reported_values"), dict) else {}
    explicit = subject_bridge if isinstance(subject_bridge, dict) else {}
    claims = (capital_claims or {}).get("claims") if isinstance(capital_claims, dict) and isinstance(capital_claims.get("claims"), dict) else {}
    missing: list[str] = []
    statuses: dict[str, str] = {}
    components: dict[str, float] = {}
    source = "incomplete"
    bridge_currency = None
    explicit.get("valuation_currency")

    ordinary_shares = explicit.get("ordinary_shares")
    if ordinary_shares is None:
        share_classes = explicit.get("share_classes")
        if isinstance(share_classes, list) and share_classes:
            try:
                ordinary_shares = sum(float(item.get("shares") or 0.0) * float(item.get("conversion_to_ordinary", 1.0)) for item in share_classes if isinstance(item, dict))
            except (TypeError, ValueError):
                ordinary_shares = None
    if ordinary_shares is None:
        ordinary_shares = explicit.get("diluted_shares")
    if ordinary_shares is None:
        ordinary_shares = reported.get("diluted_shares")
    if ordinary_shares is None:
        ordinary_shares = reported.get("shares_outstanding")
    ads_ratio = explicit.get("ads_ratio") or explicit.get("ads_ratio_ordinary_per_ads") or subject_metrics.get("ads_ratio_ordinary_per_ads")
    share_basis = str(explicit.get("share_basis") or "ordinary").lower()
    shares_ready = isinstance(ordinary_shares, (int, float)) and ordinary_shares > 0
    if not shares_ready:
        missing.append("shares")
        statuses["shares"] = "missing_and_unresolved"

    if claims:
        source = "authoritative_capital_claims"
        bridge_obj = capital_claims.get("equity_bridge") if isinstance(capital_claims.get("equity_bridge"), dict) else {}
        debt_val, debt_status, debt_ok = _claim_value_status(claims, "financial_debt")
        statuses["financial_debt"] = debt_status
        if debt_ok and debt_val is not None:
            components["financial_debt_deduction"] = debt_val
        else:
            missing.append("financial_debt")
        if "cash_and_investments" in claims:
            cash_val, cash_status, cash_ok = _claim_value_status(claims, "cash_and_investments")
            statuses["cash_and_investments"] = cash_status
            if not cash_ok or cash_val is None:
                missing.append("cash_and_investments")
            else:
                components["cash_and_investments_addition"] = cash_val
        else:
            cash_val, cash_status, cash_ok = _claim_value_status(claims, "cash_and_equivalents")
            statuses["cash_and_equivalents"] = cash_status
            if not cash_ok or cash_val is None:
                missing.append("cash_and_equivalents")
            else:
                components["cash_addition"] = cash_val
            st_val, st_status, st_ok = _claim_value_status(claims, "short_term_investments", required="short_term_investments" in claims)
            statuses["short_term_investments"] = st_status
            if not st_ok or st_val is None:
                missing.append("short_term_investments")
            else:
                components["short_term_investments_addition"] = st_val
        for claim_key, component_key in (("minority_interest", "minority_interest_deduction"), ("preferred_stock", "preferred_equity_deduction")):
            claim = claims.get(claim_key) if isinstance(claims.get(claim_key), dict) else None
            if claim is None:
                missing.append(claim_key)
                statuses[claim_key] = "missing_and_unresolved"
                continue
            status = str(claim.get("status") or "missing_and_unresolved")
            val, status, ok = _claim_value_status(claims, claim_key)
            statuses[claim_key] = status
            if not ok or val is None or status in UNRESOLVED_CLAIM_STATUSES:
                # Deductions are required when applicable; explicit inapplicable/zero is valid.
                if status in {"economically_inapplicable", "explicitly_zero", "verified_zero", "already_included_elsewhere", "independently_corroborated_absence", "evidence_bounded_immaterial"}:
                    components[component_key] = 0.0
                else:
                    missing.append(claim_key)
            else:
                components[component_key] = val
        lease_claim = claims.get("lease_liabilities") if isinstance(claims.get("lease_liabilities"), dict) else None
        if lease_claim is not None:
            lease_status = str(lease_claim.get("status") or "missing_and_unresolved")
            lease_treatment = str(lease_claim.get("economic_treatment") or "")
            lease_overlap = str(lease_claim.get("overlap_assessment") or "")
            statuses["lease_liabilities"] = lease_status
            if "operating_expense_not_ev_claim" in lease_treatment or "already_included_in_financial_debt" in lease_treatment or lease_overlap == "lease_liabilities_included_in_debt":
                components["lease_liability_deduction"] = 0.0
            elif lease_status in UNRESOLVED_CLAIM_STATUSES:
                if lease_claim.get("applicable", True):
                    missing.append("lease_liabilities")
            else:
                val, _status, ok = _claim_value_status(claims, "lease_liabilities")
                if not ok or val is None:
                    missing.append("lease_liabilities")
                else:
                    components["lease_liability_deduction"] = val
        for extra in ("pension_deficit", "asset_retirement_obligation", "deferred_acquisition_payments"):
            if extra in claims:
                val, status, ok = _claim_value_status(claims, extra)
                statuses[extra] = status
                if not ok or val is None:
                    missing.append(extra)
                else:
                    components.setdefault("other_deductions", 0.0)
                    components["other_deductions"] += val
        if explicit.get("non_operating_investments") is not None:
            nonop_val, nonop_status, nonop_ok = _explicit_component(explicit.get("non_operating_investments"), "non_operating_investments")
            statuses["non_operating_investments"] = nonop_status
            if nonop_ok and nonop_val is not None:
                components["non_operating_investments_addition"] = nonop_val
            else:
                missing.append("non_operating_investments")
        bridge_currency = (claims.get("financial_debt") or {}).get("currency")
        # The authoritative bridge's own readiness is required even if individual components were inspectable.
        if bridge_obj.get("ready") is False and not missing:
            missing.append("authoritative_equity_bridge_not_ready")
        explicit = {**explicit}
    else:
        # Explicit component contract (isolated callers). Every material claim component must be supplied
        # with a resolved status; omission is unresolved, never zero.
        source = "explicit_component_bridge"
        debt_val, debt_status, debt_ok = _explicit_component(explicit.get("financial_debt", explicit.get("debt")), "financial_debt")
        statuses["financial_debt"] = debt_status
        if debt_ok and debt_val is not None:
            components["financial_debt_deduction"] = debt_val
        else:
            missing.append("financial_debt")
        if "cash_and_investments" in explicit:
            cash_val, cash_status, cash_ok = _explicit_component(explicit.get("cash_and_investments"), "cash_and_investments")
            statuses["cash_and_investments"] = cash_status
            if cash_ok and cash_val is not None:
                components["cash_and_investments_addition"] = cash_val
            else:
                missing.append("cash_and_investments")
        else:
            cash_val, cash_status, cash_ok = _explicit_component(explicit.get("cash_and_equivalents", explicit.get("cash")), "cash_and_equivalents")
            statuses["cash_and_equivalents"] = cash_status
            if cash_ok and cash_val is not None:
                components["cash_addition"] = cash_val
            else:
                missing.append("cash_and_equivalents")
            st_val, st_status, st_ok = _explicit_component(explicit.get("short_term_investments"), "short_term_investments")
            statuses["short_term_investments"] = st_status
            if st_ok and st_val is not None:
                components["short_term_investments_addition"] = st_val
            else:
                missing.append("short_term_investments")
        for field, component in (("minority_interest", "minority_interest_deduction"), ("preferred_equity", "preferred_equity_deduction")):
            raw = explicit.get(field)
            if raw is None and field == "preferred_equity":
                raw = explicit.get("preferred_stock")
            val, status, ok = _explicit_component(raw, field)
            statuses[field] = status
            if ok and val is not None:
                components[component] = val
            else:
                missing.append(field)
        if explicit.get("debt_includes_leases") is True or explicit.get("lease_treatment") in {"included_in_debt", "operating_expense_not_ev_claim"}:
            components["lease_liability_deduction"] = 0.0
            statuses["lease_liabilities"] = "already_included_elsewhere"
        else:
            val, status, ok = _explicit_component(explicit.get("lease_liabilities", explicit.get("lease_liability_deduction_m")), "lease_liabilities")
            statuses["lease_liabilities"] = status
            if ok and val is not None:
                components["lease_liability_deduction"] = val
            else:
                missing.append("lease_liabilities")
        nonop = explicit.get("non_operating_investments", explicit.get("non_operating_investments_addition_m"))
        if nonop is not None:
            val, status, ok = _explicit_component(nonop, "non_operating_investments")
            statuses["non_operating_investments"] = status
            if ok and val is not None:
                components["non_operating_investments_addition"] = val
            else:
                missing.append("non_operating_investments")
        for extra in ("pension_deficit", "asset_retirement_obligation", "deferred_acquisition_payments"):
            if explicit.get(extra) is not None:
                val, status, ok = _explicit_component(explicit.get(extra), extra)
                statuses[extra] = status
                if ok and val is not None:
                    components.setdefault("other_deductions", 0.0)
                    components["other_deductions"] += val
                else:
                    missing.append(extra)
        bridge_currency = explicit.get("currency")

    # Currency check for the EV bridge: flows/balances and subject denominators must be in comparable units.
    subject_currency = str(explicit.get("valuation_currency") or subject_metrics.get("presentation_currency") or subject_metrics.get("currency") or "").upper() or None
    bridge_currency = str(bridge_currency or subject_currency or "").upper() or None
    currency_compatible = True
    fx = explicit.get("bridge_to_valuation_rate")
    if bridge_currency and subject_currency and bridge_currency != subject_currency:
        if isinstance(fx, (int, float)) and fx > 0:
            components = {key: (value * float(fx) if key != "shares" else value) for key, value in components.items()}
        else:
            currency_compatible = False
            missing.append("currency_translation")
    # Short-term investment status is only required when it could be material; the authoritative
    # claim assessment marks explicit applicability/absence. For explicit bridges we already required it.
    if not shares_ready:
        pass
    ready = bool(not missing and shares_ready and currency_compatible)
    denominator_shares = ordinary_shares
    ads_ratio_value = float(ads_ratio) if isinstance(ads_ratio, (int, float)) and ads_ratio > 0 else None
    if share_basis == "ads" and ads_ratio_value is not None:
        denominator_shares = float(ordinary_shares) / ads_ratio_value if shares_ready else None
    elif share_basis == "ads" and ads_ratio_value is None:
        ready = False
        missing.append("ads_ratio")
        denominator_shares = None
    return {
        "ready": ready,
        "source": source,
        "missing_claims": sorted(set(missing)),
        "claim_statuses": statuses,
        "components": components,
        "ordinary_shares": float(ordinary_shares) if shares_ready else None,
        "denominator_shares": float(denominator_shares) if denominator_shares else None,
        "ads_ratio_ordinary_per_ads": ads_ratio_value,
        "share_basis": share_basis,
        "shares_ready": shares_ready,
        "currency": bridge_currency,
        "currency_compatible": currency_compatible,
        "bridge_currency": bridge_currency,
        "valuation_currency": subject_currency,
        "status": "verified" if ready else "incomplete",
        "equity_formula": "equity = enterprise_value - financial_debt - minority_interest - preferred_equity - lease_liabilities - other_deductions + cash_and_investments + non_operating_investments",
    }


def _peer_capital_structure(  # pylint: disable=too-many-return-statements,too-many-branches
    peer: dict, metric: str, *, subject_period_end: str | None = None, subject_currency: str | None = None
) -> tuple[float | None, str]:
    """Return a verified peer multiple computed from validated fields, never trusting uncontracted EV."""
    peer = peer if isinstance(peer, dict) else {}
    period_compatible = peer.get("period_compatible") is not False
    if subject_period_end and peer.get("period_end"):
        drift = _timestamp_diff_days(subject_period_end, peer.get("period_end"))
        if drift is not None and drift > 370:
            return None, "incompatible_period"
    peer_currency = str(peer.get("valuation_currency") or peer.get("presentation_currency") or peer.get("currency") or "").upper()
    if subject_currency and peer_currency and peer_currency != str(subject_currency).upper():
        return None, "incompatible_currency"
    if metric in {"pe", "price_fcf", "price_affo", "price_ffo", "fcf_yield", "earnings_yield"}:
        market_cap = peer.get("market_cap_m", peer.get("market_cap"))
        market_cap = float(market_cap) if isinstance(market_cap, (int, float)) else None
        if market_cap is None or market_cap <= 0:
            return None, "missing_or_invalid_market_cap"
        if metric == "pe":
            den = peer.get("net_income_m")
        elif metric in {"price_fcf", "fcf_yield"}:
            den = peer.get("fcf_m", peer.get("free_cash_flow"))
        elif metric == "earnings_yield":
            den = peer.get("net_income_m")
        elif metric == "price_affo":
            den = peer.get("affo_m", peer.get("affo"))
        else:
            den = peer.get("ffo_m", peer.get("ffo"))
        if not isinstance(den, (int, float)) or not math.isfinite(float(den)) or float(den) <= 0:
            return None, "invalid_or_missing_equity_denominator"
        if metric in {"fcf_yield", "earnings_yield"}:
            return float(den) / market_cap, "validated_equity_yield"
        return market_cap / float(den), "validated_equity_multiple"
    # EV multiples require a verified enterprise value and compatible capital structure.
    if not period_compatible:
        return None, "incompatible_period"
    if peer.get("enterprise_value_verified") is True:
        ev = peer.get("enterprise_value_m")
        if not isinstance(ev, (int, float)) or ev <= 0:
            return None, "invalid_verified_ev"
        validation = "explicit_verified_ev"
    elif peer.get("capital_bridge_ready") is True and isinstance(peer.get("enterprise_value_m"), (int, float)) and peer["enterprise_value_m"] > 0:
        ev = float(peer["enterprise_value_m"])
        validation = "explicit_capital_bridge_ready_ev"
    else:
        # Legacy peer rows are validated field-by-field. Missing/non-applicable claims are not zero.
        required = ("market_cap_m", "debt_m", "cash_m", "leases_m", "minority_m", "preferred_m", "short_term_investments_m")
        if any(peer.get(key) is None for key in required):
            return None, "unverified_peer_capital_structure_missing_" + "|".join(key for key in required if peer.get(key) is None)
        stale_text = " ".join(str(item) for item in (peer.get("limitations") or []) if str(item).startswith("stale_peer_metrics"))
        if any(token in stale_text for token in ("total_debt", "financial_debt", "short_term_investments", "preferred_stock", "minority_interest", "finance_lease", "operating_lease", "leases")):
            return None, "unverified_peer_capital_structure_stale_claim"
        leases = float(peer["leases_m"])
        if leases > 0 and not (peer.get("debt_includes_finance_leases") is True or peer.get("lease_treatment") in {"included_in_debt", "operating_expense_not_ev_claim"}):
            return None, "unverified_peer_lease_treatment"
        ev = float(peer["market_cap_m"]) + float(peer["debt_m"]) + leases + float(peer["minority_m"]) + float(peer["preferred_m"]) - float(peer["cash_m"]) - float(peer["short_term_investments_m"])
        if ev <= 0:
            return None, "non_positive_peer_enterprise_value"
        validation = "reconstructed_from_verified_peer_bridge_fields"
    den_key = {"ev_ebit": ("operating_income_m", "ebit_m"), "ev_ebitda": ("ebitda_m",), "ev_revenue": ("revenue_m",)}.get(metric, (metric,))
    den = None
    for key in den_key:
        value = peer.get(key)
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            den = float(value)
            break
    if den is None or den <= 0:
        return None, "invalid_or_missing_peer_denominator"
    return ev / den, validation


def robust_relative_valuation(  # pylint: disable=too-many-branches,too-many-locals,too-many-statements
    subject_metrics: dict,
    eligible_peer_metrics: list[dict],
    *,
    subject_bridge: dict | None = None,
    capital_claims: dict | None = None,
    preferred_multiples: list[str] | None = None,
    minimum_peers: int = MINIMUM_CREDIBLE_PEERS,
    economic_profile: dict | None = None,
) -> dict:
    """Robust relative valuation with verified capital bridge, contributors and explicit refusals."""
    archetypes = (economic_profile or {}).get("archetypes") or ["diversified"]
    methods = preferred_multiples or PREFERRED_MULTIPLES.get(archetypes[0], PREFERRED_MULTIPLES["diversified"])
    peers = [row for row in eligible_peer_metrics or [] if isinstance(row, dict)]
    peers = _eligible_peer_rows(peers, "relative_valuation_comparables")
    credible_peers = [row for row in peers if row.get("peer_multiple_eligible", True) and not row.get("valuation_ineligible")]
    bridge = _subject_equity_bridge(subject_metrics, capital_claims=capital_claims, subject_bridge=subject_bridge)
    subject_period_end = subject_metrics.get("latest_period_end") if isinstance(subject_metrics, dict) else None
    subject_currency = bridge.get("valuation_currency") or (subject_metrics.get("presentation_currency") if isinstance(subject_metrics, dict) else None)
    shares = bridge.get("denominator_shares")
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
        peer_pairs = []
        rejected_peers = []
        for index, row in enumerate(credible_peers):
            ticker = row.get("ticker") or row.get("canonical_issuer_key") or f"peer_{index}"
            value, validation = _peer_capital_structure(row, metric, subject_period_end=subject_period_end, subject_currency=subject_currency)
            if value is None:
                rejected_peers.append({"ticker": ticker, "reason": validation})
            else:
                peer_pairs.append((ticker, value, row))
        stats = robust_statistics([value for _ticker, value, _row in peer_pairs])
        contributor_tickers = [ticker for ticker, _value, _row in peer_pairs]
        stats["contributors"] = contributor_tickers
        stats["rejected_peers"] = rejected_peers
        stats["sample_size_reconciles"] = stats["n"] == len(contributor_tickers)
        base_result = {
            "peer_multiple_available": stats["n"] > 0,
            "statistics": stats,
            "contributors": contributor_tickers,
            "rejected_peers": rejected_peers,
            "minimum_required": minimum_peers,
            "minimum_credible_peers": minimum_peers,
        }
        if stats["n"] < minimum_peers:
            method_results[metric] = {
                **base_result,
                "status": "insufficient_credible_peers" if stats["n"] == 0 else "insufficient_credible_peers_per_multiple",
                "sample_size": stats["n"],
                "subject_denominator_available": _subject_value(subject_metrics, denominator_map.get(metric, (None, metric))[1]) is not None,
                "enterprise_value_estimate_available": False,
                "common_equity_bridge_ready": bridge.get("ready"),
                "per_share_estimate_available": False,
                "publication_eligible": False,
                "investment_decision_eligible": False,
                "reason_codes": ["insufficient_credible_peers_per_multiple", *(["peer_capital_structure_unverified"] if rejected_peers and stats["n"] < minimum_peers else [])],
            }
            reason_codes.append("insufficient_credible_peers_per_multiple:" + metric)
            continue
        denominator_key, reported_key = denominator_map.get(metric, (None, metric))
        subject_denominator = _subject_value(subject_metrics, denominator_key) if denominator_key else _subject_value(subject_metrics, reported_key)
        if subject_denominator is None:
            subject_denominator = _subject_value(subject_metrics, reported_key)
        if subject_denominator is None:
            method_results[metric] = {
                **base_result,
                "status": "insufficient_subject_denominator",
                "sample_size": stats["n"],
                "subject_denominator_available": False,
                "enterprise_value_estimate_available": False,
                "common_equity_bridge_ready": bridge.get("ready"),
                "per_share_estimate_available": False,
                "publication_eligible": False,
                "investment_decision_eligible": False,
                "reason": f"subject denominator {reported_key} unavailable",
            }
            reason_codes.append("subject_denominator_unavailable:" + metric)
            continue
        if metric in {"fcf_yield", "earnings_yield"}:
            method_results[metric] = {
                **base_result,
                "status": "yield_reference_only",
                "sample_size": stats["n"],
                "subject_denominator_available": True,
                "enterprise_value_estimate_available": False,
                "common_equity_bridge_ready": bridge.get("ready"),
                "per_share_estimate_available": False,
                "publication_eligible": False,
                "investment_decision_eligible": False,
                "method": "median eligible peer yield; not converted to a per-share target",
                "small_sample": stats["n"] < 5,
                "concentration": stats.get("leave_one_out_sensitivity"),
            }
            continue
        if subject_denominator <= 0:
            method_results[metric] = {
                **base_result,
                "status": "invalid_negative_denominator",
                "sample_size": stats["n"],
                "subject_denominator_available": True,
                "enterprise_value_estimate_available": False,
                "common_equity_bridge_ready": bridge.get("ready"),
                "per_share_estimate_available": False,
                "publication_eligible": False,
                "investment_decision_eligible": False,
                "reason": "negative or zero subject denominator; multiple not meaningful without invalidating unrelated metrics",
            }
            reason_codes.append("negative_subject_denominator:" + metric)
            continue
        # Contributor-consistent fundamental context (not all credible peers).
        peer_growth = robust_statistics([value for value in (_peer_metric_value(row, "revenue_cagr") for _ticker, _v, row in peer_pairs) if value is not None])
        peer_margin = robust_statistics([value for value in (_peer_metric_value(row, "operating_margin") for _ticker, _v, row in peer_pairs) if value is not None])
        subject_growth = _subject_value(subject_metrics, "revenue_cagr")
        subject_margin = _subject_value(subject_metrics, "operating_margin")
        context_adjustments = {}
        if peer_growth["median"] is not None and subject_growth is not None:
            context_adjustments["growth_adjustment_factor"] = round(1.0 + 0.25 * max(-1.0, min(1.0, (subject_growth - peer_growth["median"]) / 0.10)), 4)
        if peer_margin["median"] is not None and subject_margin is not None:
            context_adjustments["margin_adjustment_factor"] = round(1.0 + 0.15 * max(-1.0, min(1.0, (subject_margin - peer_margin["median"]) / 0.10)), 4)
        if metric in {"ev_ebit", "ev_ebitda", "ev_revenue"}:
            implied_ev = stats["median"] * subject_denominator
            ev_available = True
            bridge_ready = bool(bridge.get("ready"))
            if not bridge_ready:
                method_results[metric] = {
                    **base_result,
                    "status": "multiple_available_equity_bridge_incomplete",
                    "sample_size": stats["n"],
                    "median_multiple": stats["median"],
                    "subject_denominator": subject_denominator,
                    "implied_enterprise_value_m": implied_ev,
                    "subject_denominator_available": True,
                    "enterprise_value_estimate_available": True,
                    "common_equity_bridge_ready": False,
                    "per_share_estimate_available": False,
                    "publication_eligible": False,
                    "investment_decision_eligible": False,
                    "implied_value_per_share": None,
                    "per_ordinary_share": None,
                    "per_ads_value": None,
                    "bridge_missing_claims": bridge.get("missing_claims"),
                    "bridge_status": bridge.get("status"),
                    "fundamental_context": context_adjustments,
                    "reason": "peer multiple and implied enterprise value are valid, but authoritative common-equity bridge is incomplete; per-share value withheld and no zero defaults used",
                }
                reason_codes.append("common_equity_bridge_incomplete:" + metric)
                continue
            if not shares:
                method_results[metric] = {
                    **base_result,
                    "status": "multiple_available_equity_bridge_incomplete",
                    "sample_size": stats["n"],
                    "median_multiple": stats["median"],
                    "subject_denominator": subject_denominator,
                    "implied_enterprise_value_m": implied_ev,
                    "subject_denominator_available": True,
                    "enterprise_value_estimate_available": True,
                    "common_equity_bridge_ready": False,
                    "per_share_estimate_available": False,
                    "publication_eligible": False,
                    "investment_decision_eligible": False,
                    "implied_value_per_share": None,
                    "per_ordinary_share": None,
                    "per_ads_value": None,
                    "bridge_missing_claims": ["shares"],
                    "reason": "capital bridge components verified but applicable share count/basis unavailable",
                }
                reason_codes.append("capital_bridge_unavailable:" + metric)
                continue
            components = bridge.get("components") or {}
            equity_value = (
                implied_ev
                - components.get("financial_debt_deduction", 0.0)
                - components.get("minority_interest_deduction", 0.0)
                - components.get("preferred_equity_deduction", 0.0)
                - components.get("lease_liability_deduction", 0.0)
                - components.get("other_deductions", 0.0)
                + components.get("cash_and_investments_addition", 0.0)
                + components.get("cash_addition", 0.0)
                + components.get("short_term_investments_addition", 0.0)
                + components.get("non_operating_investments_addition", 0.0)
            )
            implied = equity_value / shares
            derivation = (
                f"implied EV = median({metric}) {stats['median']} x subject denominator {subject_denominator}; "
                f"common equity = EV - verified claims + verified cash/investments ({bridge.get('source')}); "
                f"per {bridge.get('share_basis')} share = equity / {shares}"
            )
            per_share_available = True
            ev_bridge_ready = True
            extra_bridge = {
                "implied_equity_value_m": equity_value,
                "enterprise_value_bridge_ready": True,
                "bridge_components": components,
            }
        else:
            if not shares:
                method_results[metric] = {
                    **base_result,
                    "status": "insufficient_share_basis",
                    "sample_size": stats["n"],
                    "subject_denominator_available": True,
                    "enterprise_value_estimate_available": False,
                    "common_equity_bridge_ready": bridge.get("ready"),
                    "per_share_estimate_available": False,
                    "publication_eligible": False,
                    "investment_decision_eligible": False,
                    "reason": "applicable ordinary/ADS share basis unavailable",
                }
                reason_codes.append("equity_share_basis_unavailable:" + metric)
                continue
            implied_equity = stats["median"] * subject_denominator
            implied = implied_equity / shares
            derivation = f"implied equity = median({metric}) {stats['median']} x subject equity denominator {subject_denominator}; per {bridge.get('share_basis')} share = equity / {shares}"
            per_share_available = True
            ev_available = False
            ev_bridge_ready = bridge.get("ready")
            extra_bridge = {
                "implied_equity_value_m": implied_equity,
                "enterprise_value_bridge_ready": "not_required_for_equity_multiple",
                "equity_method_independent_of_ev_bridge": True,
            }
        per_ads = None
        per_ordinary = None
        ads_ratio = bridge.get("ads_ratio_ordinary_per_ads")
        if implied is not None:
            if bridge.get("share_basis") == "ads" and ads_ratio:
                per_ads = implied
                per_ordinary = implied / ads_ratio
            else:
                per_ordinary = implied
                if ads_ratio:
                    per_ads = implied * ads_ratio
        small_sample = stats["n"] < 5
        method_results[metric] = {
            **base_result,
            **extra_bridge,
            "status": "available",
            "sample_size": stats["n"],
            "median_multiple": stats["median"],
            "subject_denominator": subject_denominator,
            "subject_denominator_available": True,
            "enterprise_value_estimate_available": ev_available,
            "common_equity_bridge_ready": ev_bridge_ready,
            "per_share_estimate_available": per_share_available,
            "publication_eligible": per_share_available,
            "investment_decision_eligible": bool(per_share_available and not small_sample and stats["n"] >= minimum_peers and (stats.get("leave_one_out_sensitivity") or 0) <= 0.5),
            "implied_value_per_share": implied,
            "per_ordinary_share": per_ordinary,
            "per_ads_value": per_ads,
            "share_basis": bridge.get("share_basis"),
            "ads_ratio_ordinary_per_ads": ads_ratio,
            "small_sample": small_sample,
            "moderately_or_highly_concentrated": bool(stats.get("leave_one_out_sensitivity") is not None and stats["leave_one_out_sensitivity"] > 0.25),
            "derivation": derivation,
            "fundamental_context": context_adjustments,
            "sensitivity_range": (stats["iqr"] * subject_denominator / shares if stats["iqr"] is not None and shares else None),
            "bridge_ready_for_per_share": ev_bridge_ready if ev_available else bridge.get("ready"),
            "reason_codes": [],
        }
    available_methods = {name: row["implied_value_per_share"] for name, row in method_results.items() if row.get("status") == "available" and row.get("implied_value_per_share") is not None}
    ev_multiples_available_without_bridge = {
        name: {
            "median_multiple": row.get("median_multiple"),
            "implied_enterprise_value_m": row.get("implied_enterprise_value_m"),
            "contributors": row.get("contributors"),
            "bridge_missing_claims": row.get("bridge_missing_claims"),
        }
        for name, row in method_results.items()
        if row.get("status") == "multiple_available_equity_bridge_incomplete"
    }
    refused = not available_methods
    if refused:
        if any(row.get("peer_multiple_available") for row in method_results.values()):
            refusal_reason = "authoritative_common_equity_bridge_incomplete_or_no_equity_method"
        elif len(credible_peers) < minimum_peers:
            refusal_reason = "insufficient_credible_peers"
        else:
            refusal_reason = "no_valid_multiples_for_subject_archetype"
        if not credible_peers:
            refusal_reason = "no_qualified_relative_valuation_peers"
    else:
        refusal_reason = None
    values = list(available_methods.values())
    return {
        "schema": "robust_relative_valuation_v2",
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
        "ev_multiples_available_without_equity_bridge": ev_multiples_available_without_bridge,
        "indicative_value_range": [min(values), max(values)] if values else None,
        "valuation_reference": "no single mechanically averaged point estimate across incompatible methods; inspect method range, contributors and bridge readiness",
        "small_sample_warning": len(credible_peers) < 5,
        "concentration_disclosure": {
            "peer_count": len(credible_peers),
            "method_leave_one_out_sensitivity": {name: (row.get("statistics") or {}).get("leave_one_out_sensitivity") for name, row in method_results.items()},
            "method_contributors": {name: row.get("contributors") or [] for name, row in method_results.items()},
        },
        "subject_equity_bridge": bridge,
        "peer_side_verification_policy": (
            "EV multiples require verified peer enterprise value and capital structure; "
            "legacy rows with missing/stale claim fields or unresolved lease treatment are rejected; "
            "equity multiples use validated common-equity denominators independently"
        ),
        "reconciliation_to_common_equity": "EV multiples use the authoritative capital bridge when ready; equity multiples (P/E, P/AFFO, P/FFO, P/FCF) do not require an industrial EV bridge",
        "standalone_intrinsic_valuation_affected": False,
        "peer_market_estimates_used_as_claim_bounds": False,
        "publication_eligible": bool(not refused and any(row.get("publication_eligible") for row in method_results.values())),
        "investment_decision_eligible": bool(not refused and any(row.get("investment_decision_eligible") for row in method_results.values())),
        "limitations": [
            "industry median multiples are not mechanically applied; fundamental context and leave-one-out sensitivity are disclosed",
            "small peer samples remain visibly weak even when above the minimum credible-peer count",
            "no regressions are fitted on insufficient samples; negative/zero denominators invalidate only affected multiples",
            "peer relative valuation is kept separate from standalone intrinsic valuation, reverse DCF and analyst expectations",
            "missing/unresolved capital claims are never converted into zeros; per-share EV estimates are withheld when the subject equity bridge is incomplete",
            "peer EV multiples with unverifiable/stale capital structures are excluded rather than silently defaulted",
        ],
        "preserved_financial_comparison": bool(subject_metrics),
    }


def review_beta_and_cost_of_capital(  # pylint: disable=too-many-branches,too-many-locals,too-many-statements
    *,
    own_beta_detail: dict | None,
    peer_betas: list[dict] | None,
    cost_of_capital_inputs: dict | None = None,
    archetypes: list[str] | None = None,
    existing_reliability_weighted_beta: float | None = None,
) -> dict:
    """Review peer beta evidence without defaulting reliability/leverage or auto-changing WACC."""
    inputs = cost_of_capital_inputs or {}
    own = own_beta_detail or {}
    beta_reliability = inputs.get("beta_reliability") if isinstance(inputs.get("beta_reliability"), dict) else {}
    own_base_beta = own.get("selected_own_beta") if isinstance(own.get("selected_own_beta"), (int, float)) else own.get("beta") if isinstance(own.get("beta"), (int, float)) else None
    if own_base_beta is None:
        own_base_beta = beta_reliability.get("raw_company_beta") if isinstance(beta_reliability.get("raw_company_beta"), (int, float)) else None
    existing_estimate = existing_reliability_weighted_beta if isinstance(existing_reliability_weighted_beta, (int, float)) else None
    if existing_estimate is None and isinstance(beta_reliability.get("selected_company_beta"), (int, float)):
        existing_estimate = float(beta_reliability["selected_company_beta"])
    if existing_estimate is None and isinstance(own.get("selected_company_beta"), (int, float)):
        existing_estimate = float(own["selected_company_beta"])
    if existing_estimate is None:
        existing_estimate = own_base_beta
    own_beta = own_base_beta if isinstance(own_base_beta, (int, float)) else existing_estimate
    archetypes = archetypes or ["diversified"]
    financial_issuer = any(a in {"bank", "insurer", "insurance", "capital_markets"} for a in archetypes)
    accepted, rejected = [], []
    for peer in peer_betas or []:
        if not isinstance(peer, dict):
            continue
        ticker = peer.get("ticker") or peer.get("peer_id") or peer.get("peer")
        detail = peer.get("beta_detail") if isinstance(peer.get("beta_detail"), dict) else {}
        beta = peer.get("beta") if isinstance(peer.get("beta"), (int, float)) else peer.get("levered_beta")
        if beta is None and isinstance(detail.get("beta"), (int, float)):
            beta = detail["beta"]
        status = str(peer.get("status") or detail.get("status") or "").lower()
        observations = peer.get("observations") if peer.get("observations") is not None else detail.get("observations")
        correlation = peer.get("correlation") if isinstance(peer.get("correlation"), (int, float)) else detail.get("correlation")
        window = peer.get("window") or detail.get("window")
        source = str(peer.get("source") or detail.get("source") or "")
        reason = None
        # Economic eligibility must be explicit; available numeric beta is not proof of eligibility.
        economic_eligible = (
            peer.get("cost_of_capital_eligible") is True
            or peer.get("eligible_economic") is True
            or str(peer.get("selection_basis") or "") in {"business_risk_similarity", "cost_of_capital_peer_basket", "business_risk", "return_comovement"}
        )
        identity_verified = peer.get("identity_verified") is True or peer.get("identity_status") == "verified"
        if peer.get("cost_of_capital_eligible") is False:
            reason = "not_cost_of_capital_eligible"
        elif not economic_eligible:
            reason = "missing_cost_of_capital_economic_eligibility"
        elif str(peer.get("selection_basis") or "") == "valuation_similarity_only":
            reason = "valuation_similarity_alone_not_business_risk"
        elif not identity_verified:
            reason = "unverified_issuer_identity"
        elif not isinstance(beta, (int, float)) or not math.isfinite(float(beta)):
            reason = "missing_beta"
        elif peer.get("beta_reliable") is False or peer.get("reliable") is False or peer.get("regression_reliable") is False:
            reason = "unreliable_regression"
        elif status and status not in {"ok", "available", "verified", "passed"}:
            reason = f"regression_status:{status}"
        elif not status and observations is None:
            reason = "missing_regression_evidence_status"
        elif not isinstance(observations, (int, float)) or float(observations) < 36:
            reason = "inadequate_observation_history"
        elif not isinstance(correlation, (int, float)) or float(correlation) < 0.20:
            reason = "low_regression_correlation_or_missing"
        elif window is not None and "daily" in str(window).lower() and float(observations) < 126:
            reason = "short_window"
        elif peer.get("currency_mismatch") is True:
            reason = "currency_inconsistent_returns"
        elif peer.get("benchmark_mismatch") is True:
            reason = "market_benchmark_mismatch"
        elif peer.get("corporate_action_unadjusted") is True:
            reason = "corporate_action_unadjusted"
        elif "adjusted" not in source.lower() and "benchmark" not in source.lower() and "frozen" not in source.lower() and source:
            # Sources without adjusted-close/benchmark provenance are not accepted as regression evidence.
            reason = "unverified_corporate_action_or_benchmark_provenance"
        if reason:
            rejected.append({"ticker": ticker, "reason": reason, "beta": beta if isinstance(beta, (int, float)) else None})
        else:
            accepted.append({**peer, "_resolved_beta": float(beta), "_observations": observations, "_correlation": correlation, "_source": source})
    raw_numeric = []
    for peer in peer_betas or []:
        if not isinstance(peer, dict):
            continue
        val = peer.get("beta") if isinstance(peer.get("beta"), (int, float)) else (peer.get("beta_detail") or {}).get("beta") if isinstance(peer.get("beta_detail"), dict) else None
        if isinstance(val, (int, float)) and math.isfinite(float(val)):
            raw_numeric.append(float(val))
    raw_stats = robust_statistics(raw_numeric)
    eligible_values = [peer["_resolved_beta"] for peer in accepted]
    eligible_stats = robust_statistics(eligible_values)
    raw_distribution = sorted(raw_numeric)
    eligible_distribution = sorted(eligible_values)
    peer_median = eligible_stats["median"]
    peer_derived = peer_median
    bottom_up = None
    leverage_sufficient = False
    target_de = inputs.get("target_debt_to_equity")
    if target_de is None and isinstance(inputs.get("capital_structure"), dict):
        target_de = inputs["capital_structure"].get("target_debt_to_equity") or inputs["capital_structure"].get("debt_to_equity")
    target_tax = inputs.get("tax_rate")
    peer_levered_ready = bool(accepted) and all(isinstance(peer.get("debt_to_equity"), (int, float)) and float(peer["debt_to_equity"]) >= 0 for peer in accepted)
    if accepted and not financial_issuer and peer_levered_ready and isinstance(target_de, (int, float)) and isinstance(target_tax, (int, float)):
        try:
            bottom_up = bottom_up_beta(
                [
                    {
                        "peer_id": peer.get("ticker") or peer.get("peer_id"),
                        "levered_beta": peer["_resolved_beta"],
                        "tax_rate": peer.get("tax_rate", target_tax),
                        "debt_to_equity": float(peer["debt_to_equity"]),
                        "debt_beta": peer.get("debt_beta", 0.0),
                        "source": peer.get("_source") or "peer_beta",
                    }
                    for peer in accepted
                ],
                target_tax_rate=float(target_tax),
                target_debt_to_equity=float(target_de),
                debt_beta=0.0,
                aggregate="median",
            )
            peer_derived = bottom_up.get("relevered_beta")
            leverage_sufficient = True
        except (ModelValidationError, KeyError, ValueError):
            bottom_up = None
            leverage_sufficient = False
    elif financial_issuer:
        # Industrial Hamada is not applied to banks/insurers; raw equity beta median remains the peer reference.
        peer_derived = peer_median
        leverage_sufficient = False
    reliability = str(own.get("reliability") or beta_reliability.get("status") or "medium").lower()
    own_weight = {"high": 0.80, "medium": 0.60, "low": 0.40}.get(reliability, 0.60)
    peer_influence_applied = False
    peer_weight = 0.0
    peer_influence_reason = None
    if len(accepted) < 3:
        peer_influence_reason = "fewer_than_three_eligible_beta_peers; peer estimate is diagnostic only"
        peer_derived = peer_median if eligible_values else None
    elif not financial_issuer and not leverage_sufficient:
        peer_influence_reason = "leverage_or_target_capital_structure_insufficient; no Hamada unlever/relever and no combined peer beta"
        peer_derived = peer_median
    elif peer_median is None:
        peer_influence_reason = "no_eligible_peer_beta"
    else:
        dispersion = eligible_stats.get("dispersion")
        if dispersion is None:
            dispersion = (max(eligible_values) - min(eligible_values)) / abs(peer_median) if peer_median else None
        dispersion_factor = max(0.25, 1.0 - min(1.0, float(dispersion or 0.0) / 1.5))
        count_factor = min(1.0, (len(accepted) - 2) / 4.0)
        quality_values = []
        for peer in accepted:
            corr = float(peer.get("_correlation") or 0.0)
            corr_quality = max(0.0, min(1.0, (corr - 0.20) / 0.40))
            sim_conf = str(peer.get("economic_similarity_confidence") or "medium").lower()
            sim_quality = {"high": 1.0, "medium": 0.7, "low": 0.4}.get(sim_conf, 0.7)
            quality_values.append(corr_quality * sim_quality)
        quality = statistics.mean(quality_values) if quality_values else 0.0
        peer_weight = 0.30 * count_factor * dispersion_factor * quality
        if peer_weight >= 0.01 and isinstance(own_beta, (int, float)) and isinstance(peer_derived, (int, float)):
            peer_influence_applied = True
            peer_influence_reason = "eligible peer sample with count/dispersion/reliability/similarity weighting"
        else:
            peer_weight = 0.0
            peer_influence_reason = "peer weight below minimum after count/dispersion/quality filters"
    if peer_influence_applied and isinstance(own_beta, (int, float)) and isinstance(peer_derived, (int, float)):
        total_weight = own_weight + peer_weight
        proposed_beta = (own_beta * own_weight + peer_derived * peer_weight) / total_weight
        normalized_peer_influence = peer_weight / total_weight
    else:
        proposed_beta = existing_estimate if isinstance(existing_estimate, (int, float)) else own_beta
        normalized_peer_influence = 0.0
    adopted_beta = existing_estimate if isinstance(existing_estimate, (int, float)) else own_beta
    risk_free = inputs.get("risk_free_rate")
    erp = inputs.get("equity_risk_premium")
    pretax_debt = inputs.get("cost_of_debt")
    if isinstance(pretax_debt, dict):
        pretax_debt = pretax_debt.get("selected_pre_tax_cost_of_debt")
    if pretax_debt is None:
        pretax_debt = inputs.get("pre_tax_cost_of_debt")
    tax = inputs.get("tax_rate")
    capital_structure = inputs.get("capital_structure") if isinstance(inputs.get("capital_structure"), dict) else {}
    equity_weight = capital_structure.get("equity_weight") if isinstance(capital_structure.get("equity_weight"), (int, float)) else inputs.get("equity_weight")
    debt_weight = capital_structure.get("debt_weight") if isinstance(capital_structure.get("debt_weight"), (int, float)) else inputs.get("debt_weight")
    # WACC review is computed only when the existing cost-of-capital inputs are complete; no invented weights.
    wacc_inputs_ready = all(isinstance(value, (int, float)) for value in (risk_free, erp, tax, equity_weight, debt_weight))

    def _wacc(beta_value):
        if not wacc_inputs_ready or not isinstance(beta_value, (int, float)):
            return None
        cost_equity = float(risk_free) + float(beta_value) * float(erp)
        debt_component = 0.0
        if isinstance(pretax_debt, (int, float)):
            debt_component = float(debt_weight) * float(pretax_debt) * (1.0 - float(tax))
        return float(equity_weight) * cost_equity + debt_component

    wacc_before = _wacc(existing_estimate if isinstance(existing_estimate, (int, float)) else own_beta)
    wacc_proposed = _wacc(proposed_beta)
    wacc_change = (wacc_proposed - wacc_before) if wacc_proposed is not None and wacc_before is not None else None
    warnings = []
    if len(accepted) < 3:
        warnings.append("fewer_than_three_eligible_beta_peers")
    if raw_numeric and max(raw_numeric) - min(raw_numeric) > 0.8:
        warnings.append("wide_peer_beta_dispersion")
    if financial_issuer:
        warnings.append("industrial_hamada_not_applied_to_financial_issuer")
    if rejected:
        warnings.append("some_peer_betas_rejected")
    if eligible_values and any(not isinstance(peer.get("debt_to_equity"), (int, float)) for peer in accepted):
        warnings.append("peer_leverage_missing_no_hamada_adjustment")
    if not peer_influence_applied:
        warnings.append("peer_beta_diagnostic_only_not_combined")
    return {
        "schema": "peer_beta_review_v2",
        "available": isinstance(adopted_beta, (int, float)) or isinstance(peer_median, (int, float)),
        "own_historical_equity_beta": own_beta,
        "own_beta_reliability": reliability,
        "own_beta_detail": {
            "correlation": own.get("correlation") or beta_reliability.get("correlation"),
            "observations": own.get("observations") or beta_reliability.get("observations"),
            "source": own.get("source"),
            "window": own.get("window"),
        },
        "existing_reliability_weighted_beta": existing_estimate,
        "existing_production_beta": existing_estimate,
        "peer_raw_beta_distribution": {"values": raw_distribution, "statistics": raw_stats, "n": len(raw_numeric)},
        "eligible_peer_beta_distribution": {"values": eligible_distribution, "statistics": eligible_stats, "n": len(eligible_values)},
        "peer_median_equity_beta": peer_median,
        "peer_median_equity_beta_raw": raw_stats.get("median"),
        "peer_derived_business_risk_beta": peer_derived,
        "peer_leverage_sufficient_for_hamada": leverage_sufficient,
        "peer_bottom_up": bottom_up,
        "proposed_peer_informed_beta": proposed_beta,
        "combined_peer_reviewed_beta": proposed_beta,
        "peer_influence_applied": peer_influence_applied,
        "peer_influence_weight": normalized_peer_influence,
        "own_weight": own_weight,
        "peer_weight": peer_weight,
        "peer_influence_reason": peer_influence_reason,
        "adopted_beta": adopted_beta,
        "adopted_beta_source": "existing_reliability_weighted_beta_unchanged" if isinstance(existing_estimate, (int, float)) else "own_historical_beta_unchanged",
        "adoption_rationale": "Peer beta evidence is a diagnostic review input; it does not automatically modify the authoritative cost of capital.",
        "accepted_peers": [peer.get("ticker") or peer.get("peer_id") for peer in accepted],
        "rejected_peers": rejected,
        "contributors": [peer.get("ticker") or peer.get("peer_id") for peer in accepted],
        "sample_size": len(accepted),
        "sample_size_reconciles": len(accepted) == len([peer.get("ticker") or peer.get("peer_id") for peer in accepted]),
        "selection_policy": (
            "beta peers must be verified cost-of-capital/business-risk candidates with reliable regression evidence; valuation similarity alone rejected; bank/insurer industrial Hamada not applied"
        ),
        "wacc_before_peer_review": wacc_before,
        "wacc_after_peer_review": wacc_proposed,
        "wacc_proposed_with_peer_review": wacc_proposed,
        "wacc_change": wacc_change,
        "wacc_change_is_diagnostic_not_applied": True,
        "wacc_adopted": wacc_before,
        "wacc_inputs_ready": wacc_inputs_ready,
        "effect_on_intrinsic_valuation": "diagnostic only; no automatic cost-of-capital/intrinsic valuation overwrite and no clamping toward market outcomes",
        "financial_issuer": financial_issuer,
        "warnings": warnings,
        "limitations": [
            "available beta values without economic eligibility and reliable regression metadata are rejected",
            "missing debt-to-equity is not defaulted to zero; unjustified Hamada unlever/relever is refused",
            "peer beta weighting declines with peer count, dispersion, regression quality and economic similarity; small samples are diagnostic only",
            "unlevering/relevering applied only where economically justified; not to banks/insurers",
            "peer-informed beta is never automatically adopted as authoritative cost of capital",
        ],
    }
